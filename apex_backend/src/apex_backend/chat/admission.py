"""In-flight admission control and stream JWT checks."""
from __future__ import annotations

import asyncio
import json
import os
import queue
import re
import threading
import time
import traceback
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse

from apex_backend.addons.auth.jwt_auth import is_auth_enabled, verify_jwt
from apex_backend.addons.auth.user_validation import validate_user
from apex_backend.core.logging.structured_logging import get_logger, request_id_var

from apex_backend.models import ChatInstruction, Message, PptOptions
from apex_backend.chat.sse import format_sse
from apex_backend.infrastructure.session_manager import session_manager
from apex_backend.libs.storage.artifact_store import artifact_store
from apex_backend.infrastructure import redis_store

from apex_backend.libs.agent import run_agent, AgentCallbacks
from apex_backend.libs.tools import FileStore, TOOLS, summarize_pdf_via_service
from apex_backend.features.pdf_summarizer import (
    SummarizerError,
    SummarizerUnavailable,
    attached_pdf_names,
    build_followup_context,
    wants_pdf_summary,
)
from apex_backend.libs.llm import summarize_images, set_apex_turn, reset_apex_turn
from apex_backend.core.guardrail_blocks import (
    GuardrailBlockedError,
    WITHHELD_HISTORY_TEXT,
    blocked_category,
    contains_block,
    friendly_block_message,
    is_blocked,
)
from apex_backend.core import code_generation_policy as code_policy

from apex_backend.libs.agent.intent_prompts import intent_instruction_from_hint
from apex_backend.core.logging.api_logger import log_image_summary, log_helpdesk_chatbot
from apex_backend.core.audit.database_audit import log_feature_access

logger = get_logger("apex.routes_chat")

_CONTENT_ANALYSIS_TOOL_CATEGORIES = {"pdf", "excel", "word", "csv", "html", "code"}

# Maximum time (seconds) the agent thread may run before we forcibly provide
# an error response to the client. Configurable via env.
MAX_AGENT_TIMEOUT_S = int(os.environ.get("APEX_AGENT_TIMEOUT_S", "600"))
MAX_INFLIGHT_REQUESTS = max(1, int(os.environ.get("APEX_MAX_INFLIGHT_REQUESTS", "500")))
MAX_INFLIGHT_PER_USER = max(1, int(os.environ.get("APEX_MAX_INFLIGHT_PER_USER", "3")))
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_ACTIVE = 0
_INFLIGHT_BY_USER: dict[str, int] = {}


def _try_acquire_inflight_slot(login_id: str) -> tuple[bool, str]:
    """Best-effort in-process admission control to prevent thread stampede."""
    global _INFLIGHT_ACTIVE
    lid = (login_id or "").strip() or "_unknown_"
    with _INFLIGHT_LOCK:
        user_count = _INFLIGHT_BY_USER.get(lid, 0)
        if _INFLIGHT_ACTIVE >= MAX_INFLIGHT_REQUESTS:
            return False, "global_busy"
        if user_count >= MAX_INFLIGHT_PER_USER:
            return False, "user_busy"
        _INFLIGHT_ACTIVE += 1
        _INFLIGHT_BY_USER[lid] = user_count + 1
        return True, "ok"


def _release_inflight_slot(login_id: str) -> None:
    global _INFLIGHT_ACTIVE
    lid = (login_id or "").strip() or "_unknown_"
    with _INFLIGHT_LOCK:
        if _INFLIGHT_ACTIVE > 0:
            _INFLIGHT_ACTIVE -= 1
        user_count = _INFLIGHT_BY_USER.get(lid, 0)
        if user_count <= 1:
            _INFLIGHT_BY_USER.pop(lid, None)
        else:
            _INFLIGHT_BY_USER[lid] = user_count - 1


def _bearer_payload_from_http_request(request: Request) -> Optional[dict]:
    """Return JWT claims or None if missing/invalid."""
    auth = request.headers.get("Authorization") or request.headers.get("authorization")
    if not auth:
        return None
    try:
        scheme, token = auth.split(None, 1)
        if scheme.lower() != "bearer":
            return None
        return verify_jwt(token.strip())
    except ValueError:
        return None


def _bearer_payload_from_websocket(websocket: WebSocket) -> Optional[dict]:
    """Accept ``Authorization: Bearer`` or ``?access_token=`` / ``?token=`` (browser WS has no headers)."""
    auth = websocket.headers.get("authorization") or websocket.headers.get("Authorization")
    if auth:
        try:
            scheme, token = auth.split(None, 1)
            if scheme.lower() != "bearer":
                return None
            return verify_jwt(token.strip())
        except ValueError:
            return None
    raw = websocket.query_params.get("access_token") or websocket.query_params.get("token")
    if raw:
        return verify_jwt(raw.strip())
    return None


def _jwt_allows_chat_stream_read(
    payload: dict,
    acl_login_id: str,
    acl_session_id: Optional[str],
) -> bool:
    """Allow stream reads when JWT ``sub`` matches stored login_id (IDAM-style tokens), or when
    JWT ``jti`` matches the chat ``session_id`` (Next.js tokens use a fixed ``sub`` such as
    ``apex-nsegpt`` while ``login_id`` in the POST body is the real user id).
    """
    if not payload:
        return False
    sub = payload.get("sub")
    if acl_login_id and sub == acl_login_id:
        return True
    jti = payload.get("jti")
    if acl_session_id and jti is not None:
        return str(jti).strip() == str(acl_session_id).strip()
    return False


def _production_env() -> bool:
    """Same production detection as jwt_auth.get_jwt_secret."""
    return os.environ.get("APEX_ENV", "").lower() in ("production", "prod") or \
        os.environ.get("NODE_ENV", "").lower() == "production"


def _dev_trust_body_user_for_profile() -> bool:
    """APEX_DEV_TRUST_BODY_USER_FOR_PROFILE: local development only.

    While JWT auth is disabled, lets the request-body ``user`` read and update
    that user's profile. Off by default and always off in production.
    """
    raw = os.environ.get("APEX_DEV_TRUST_BODY_USER_FOR_PROFILE", "0").strip().lower()
    if raw not in ("1", "true", "yes", "on"):
        return False
    if _production_env():
        logger.warning(
            "[APEX chat] APEX_DEV_TRUST_BODY_USER_FOR_PROFILE ignored in production"
        )
        return False
    return True


def _resolve_profile_identity(
    auth_enabled: bool,
    payload: Optional[dict],
    body_login_id: str,
) -> "tuple[str, bool, Optional[str]]":
    """Decide which login this chat request may use for the user profile.

    Returns (login_id, profile_access, error_code); error_code means reject.
    With auth enabled the verified JWT ``sub`` is the identity: a missing
    body user takes it, a different body user is rejected. With auth
    disabled there is no verified identity, so the profile is used only when
    the local-development setting allows the body user.
    """
    body_login_id = (body_login_id or "").strip()
    if auth_enabled:
        sub = str((payload or {}).get("sub") or "").strip()
        if not sub:
            return body_login_id, False, "AUTH_INVALID_TOKEN"
        if body_login_id and body_login_id != sub:
            return body_login_id, False, "USER_IDENTITY_MISMATCH"
        return sub, True, None
    return body_login_id, bool(body_login_id) and _dev_trust_body_user_for_profile(), None


def _assert_stream_reader_allowed_request(request: Request, request_id: str) -> Optional[JSONResponse]:
    """Enforce that the JWT corresponds to whoever opened this chat stream (login or session)."""
    if not is_auth_enabled():
        return None
    payload = _bearer_payload_from_http_request(request)
    if not payload:
        return JSONResponse(
            status_code=401,
            content={
                "success": False,
                "error_code": "AUTH_INVALID_TOKEN",
                "message": "Authentication required for this stream.",
            },
        )
    entry = redis_store.get_chat_stream_acl_entry(request_id)
    if not entry or not entry.get("login_id"):
        return JSONResponse(
            status_code=403,
            content={
                "success": False,
                "error_code": "STREAM_NOT_FOUND",
                "message": "Stream not found or access denied.",
            },
        )
    sess = entry.get("session_id")
    if not _jwt_allows_chat_stream_read(payload, entry["login_id"], sess or None):
        return JSONResponse(
            status_code=403,
            content={
                "success": False,
                "error_code": "STREAM_FORBIDDEN",
                "message": "Not allowed to read this stream.",
            },
        )
    return None

