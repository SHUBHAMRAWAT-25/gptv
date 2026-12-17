"""FastAPI routes for chat streaming."""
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

from apex_backend.chat.admission import (
    MAX_AGENT_TIMEOUT_S,
    MAX_INFLIGHT_REQUESTS,
    MAX_INFLIGHT_PER_USER,
    _INFLIGHT_ACTIVE,
    _assert_stream_reader_allowed_request,
    _bearer_payload_from_http_request,
    _bearer_payload_from_websocket,
    _jwt_allows_chat_stream_read,
    _resolve_profile_identity,
    _try_acquire_inflight_slot,
)
from apex_backend.chat.agent_thread import _run_agent_thread
from apex_backend.chat.instruction import _parse_frontend_body
from apex_backend.chat.streaming import RedisStreamProxy

router = APIRouter()

@router.post("/chat")
@router.post("/chat/{_param}")
async def chat_endpoint(request: Request, background_tasks: BackgroundTasks, _param: str = ""):
    req_id = request_id_var.get(None) or "-"

    # ── Parse body safely ────────────────────────────────────────────────────
    try:
        body = await request.json()
    except Exception:
        logger.warning("[APEX chat] malformed JSON body from client")
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error_code": "INVALID_JSON",
                "message": "Request body must be valid JSON.",
                "request_id": req_id,
            },
        )

    if not isinstance(body, dict):
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error_code": "INVALID_BODY",
                "message": "Request body must be a JSON object.",
                "request_id": req_id,
            },
        )

    logger.info(
        "[APEX chat] POST /chat tool_id=%s mode=%s",
        body.get("tool_id"),
        body.get("mode"),
        # Deliberately NOT logging message text or file names (PII risk)
    )

    # ── Parse instruction ─────────────────────────────────────────────────────
    try:
        if "tool_id" in body:
            instruction = _parse_frontend_body(body)
        else:
            instruction = ChatInstruction(**body)
    except Exception as parse_exc:
        logger.warning("[APEX chat] instruction parse error: %s", parse_exc)
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "error_code": "VALIDATION_ERROR",
                "message": "Invalid request format.",
                "request_id": req_id,
            },
        )

    # ── Profile identity ──────────────────────────────────────────────────────
    _auth_on = is_auth_enabled()
    _login, profile_access, _identity_error = _resolve_profile_identity(
        _auth_on,
        _bearer_payload_from_http_request(request) if _auth_on else None,
        instruction.login_id if isinstance(instruction.login_id, str) else "",
    )
    if _identity_error:
        mismatch = _identity_error == "USER_IDENTITY_MISMATCH"
        logger.warning("[APEX chat] rejected request: %s", _identity_error)
        return JSONResponse(
            status_code=403 if mismatch else 401,
            content={
                "success": False,
                "error_code": _identity_error,
                "message": (
                    "Request user does not match the authenticated user."
                    if mismatch else "Authentication required."
                ),
                "request_id": req_id,
            },
        )
    instruction.login_id = _login

    # ── Basic field validation ────────────────────────────────────────────────
    if not instruction.login_id or not isinstance(instruction.login_id, str):
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error_code": "MISSING_LOGIN_ID",
                "message": "login_id is required.",
                "request_id": req_id,
            },
        )
    if not instruction.session_id or not isinstance(instruction.session_id, str):
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error_code": "MISSING_SESSION_ID",
                "message": "session_id is required.",
                "request_id": req_id,
            },
        )

    # ── Auth validation ───────────────────────────────────────────────────────
    if is_auth_enabled() and not validate_user(instruction.login_id):
        return JSONResponse(
            status_code=403,
            content={
                "success": False,
                "error_code": "USER_NOT_AUTHORIZED",
                "message": "User is not authorized to use this service.",
                "request_id": req_id,
            },
        )

    try:
        from .audit_log import record_audit_from_chat
        record_audit_from_chat(body, instruction)
    except Exception as audit_exc:
        logger.warning("[APEX chat] audit log skipped: %s", audit_exc)

    msg_id = (instruction.message.message_id or "").strip()
    inflight_key = (instruction.thread_id or "").strip() or instruction.session_id
    stream_req_id, start_new_turn = redis_store.register_or_get_inflight_turn(
        instruction.login_id,
        inflight_key,
        msg_id,
        req_id,
    )
    if not start_new_turn:
        logger.info(
            "[APEX chat] deduped POST login=%s thread=%s message_id=%s → request_id=%s",
            instruction.login_id,
            inflight_key,
            msg_id,
            stream_req_id,
        )
        return JSONResponse(
            content={
                "request_id": stream_req_id,
                "status": "processing",
                "deduped": True,
            }
        )

    redis_store.init_chat_stream_acl(
        req_id,
        instruction.login_id,
        instruction.session_id or None,
    )

    # Check Redis availability before processing
    if not redis_store.is_redis_available():
        logger.warning("[APEX chat] Redis unavailable - rejecting request")
        return JSONResponse(
            status_code=503,
            content={
                "success": False,
                "error_code": "REDIS_UNAVAILABLE",
                "message": "Service temporarily unavailable. Please try again later.",
                "request_id": req_id,
            },
        )

    proxy = RedisStreamProxy(req_id)
    acquired, reason = _try_acquire_inflight_slot(instruction.login_id)
    if not acquired:
        wait_hint = "Please retry in a few seconds."
        if reason == "user_busy":
            message = (
                f"You already have {MAX_INFLIGHT_PER_USER} request(s) in progress. "
                f"{wait_hint}"
            )
        else:
            message = (
                "Service is under heavy load right now. "
                f"{wait_hint}"
            )
        logger.warning(
            "[APEX chat] admission denied reason=%s login=%s active=%s limit=%s",
            reason,
            instruction.login_id,
            _INFLIGHT_ACTIVE,
            MAX_INFLIGHT_REQUESTS,
        )
        return JSONResponse(
            status_code=429,
            content={
                "success": False,
                "error_code": "SERVER_BUSY",
                "message": message,
                "request_id": req_id,
            },
        )

    thread = threading.Thread(
        target=_run_agent_thread,
        args=(instruction, proxy, req_id, instruction.login_id, profile_access),
        daemon=True,
    )
    thread.start()

    # ── Thread timeout watchdog ───────────────────────────────────────────────
    # If the agent thread doesn't finish within MAX_AGENT_TIMEOUT_S, push an
    # error sentinel so the SSE stream closes cleanly instead of hanging forever.
    def _watchdog():
        thread.join(timeout=MAX_AGENT_TIMEOUT_S)
        if thread.is_alive():
            logger.error(
                "[APEX chat] agent thread timed out after %ss for session=%s",
                MAX_AGENT_TIMEOUT_S,
                instruction.session_id,
            )
            try:
                proxy.put(("answer", {"content": (
                    "The request took too long to complete. "
                    "**Please try again** with a more focused question."
                )}))
                proxy.put(None)
            except Exception:
                pass

    threading.Thread(target=_watchdog, daemon=True, name="apex-watchdog").start()

    return JSONResponse(content={
        "request_id": req_id,
        "status": "processing"
    })


# ── Resilient Streaming Endpoints ────────────────────────────────────────────

@router.get("/chat/stream/{request_id}")
async def chat_stream_sse(request: Request, request_id: str, last_index: int = 0):
    """Reliable SSE endpoint reading from Redis."""
    denied = _assert_stream_reader_allowed_request(request, request_id)
    if denied:
        return denied

    # Check Redis availability
    if not redis_store.is_redis_available():
        logger.warning("[APEX chat] Redis unavailable for stream request_id=%s", request_id)
        return JSONResponse(
            status_code=503,
            content={
                "success": False,
                "error_code": "REDIS_UNAVAILABLE",
                "message": "Service temporarily unavailable.",
            },
        )

    async def sse_publisher():
        idx = last_index
        while True:
            events, status, is_complete, next_idx = redis_store.get_chat_stream(request_id, idx)
            for ev in events:
                yield format_sse(ev["type"], ev["data"])
            idx = next_idx
            if is_complete:
                yield format_sse("done", {})
                break
            await asyncio.sleep(0.05)
            
    return StreamingResponse(
        sse_publisher(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

@router.websocket("/ws/chat/{request_id}")
async def chat_stream_ws(websocket: WebSocket, request_id: str):
    """WebSocket stream endpoint reading from Redis."""
    # Check Redis availability
    if not redis_store.is_redis_available():
        logger.warning("[APEX chat] Redis unavailable for WS stream request_id=%s", request_id)
        await websocket.close(code=4403, reason="Service temporarily unavailable")
        return

    if is_auth_enabled():
        payload = _bearer_payload_from_websocket(websocket)
        if not payload:
            await websocket.close(code=4401, reason="Unauthorized")
            return
        entry = redis_store.get_chat_stream_acl_entry(request_id)
        if not entry or not entry.get("login_id"):
            await websocket.close(code=4403, reason="Forbidden")
            return
        sess = entry.get("session_id")
        if not _jwt_allows_chat_stream_read(payload, entry["login_id"], sess or None):
            await websocket.close(code=4403, reason="Forbidden")
            return

    await websocket.accept()
    idx = 0
    # Wait for client to send initial index if any
    try:
        data = await asyncio.wait_for(websocket.receive_json(), timeout=2.0)
        idx = data.get("last_index", 0)
    except Exception:
        pass # default to 0
        
    try:
        while True:
            events, status, is_complete, next_idx = redis_store.get_chat_stream(request_id, idx)
            cursor = idx
            for ev in events:
                await websocket.send_json({"type": ev["type"], "data": ev["data"], "index": cursor})
                cursor += 1
            idx = next_idx
            if is_complete:
                await websocket.send_json({"type": "done", "index": idx})
                break
            await asyncio.sleep(0.05)
    except WebSocketDisconnect:
        logger.info(f"[APEX chat] WS client disconnected request_id={request_id}")
    except Exception as e:
        logger.error(f"[APEX chat] WS error: {e}")

@router.get("/chat/result/{request_id}")
async def chat_result_poll(request: Request, request_id: str, last_index: int = 0):
    """Short polling endpoint guaranteed to circumvent WAF strictness."""
    denied = _assert_stream_reader_allowed_request(request, request_id)
    if denied:
        return denied

    # Check Redis availability
    if not redis_store.is_redis_available():
        logger.warning("[APEX chat] Redis unavailable for poll request_id=%s", request_id)
        return JSONResponse(
            status_code=503,
            content={
                "success": False,
                "error_code": "REDIS_UNAVAILABLE",
                "message": "Service temporarily unavailable.",
            },
        )
    events, status, is_complete, next_idx = redis_store.get_chat_stream(request_id, last_index)
    return {
        "status": status,
        "is_complete": is_complete,
        "events": events,
        "next_index": next_idx,
    }

