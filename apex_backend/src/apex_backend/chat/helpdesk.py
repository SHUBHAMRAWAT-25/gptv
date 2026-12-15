"""NSE Helpdesk Q&A proxy."""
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

# NSE Helpdesk Q&A (separate uvicorn app, e.g. python -m uvicorn api.main:app --port 8002)
# When the UI sends hint/action == "helpdesk_qa", we HTTP POST to this service instead of run_agent.
def _helpdesk_qa_base_url() -> str:
    return (os.environ.get("APEX_HELPDESK_QA_BASE") or "http://127.0.0.1:8002").rstrip("/")


def _helpdesk_qa_path() -> str:
    p = (os.environ.get("APEX_HELPDESK_QA_PATH") or "/api/chat").strip()
    if not p.startswith("/"):
        p = "/" + p
    return p


def _hint_is_helpdesk_qa(hint: Optional[str]) -> bool:
    if not hint or not str(hint).strip():
        return False
    return str(hint).strip().lower() == "helpdesk_qa"


def _instruction_is_helpdesk_rag(instruction: ChatInstruction) -> bool:
    """Route to NSE helpdesk proxy when hint/tool_id targets helpdesk or document RAG."""
    if _hint_is_helpdesk_qa(getattr(instruction, "hint", None)):
        return True
    tid = getattr(instruction, "tool_id", None)
    if tid is None:
        return False
    return str(tid).strip().lower() in ("helpdesk_qa", "document_qa")


def _nse_helpdesk_session_id(instruction: ChatInstruction) -> str:
    """NSE ChatRequest.session_id must be a non-null string (thread preferred for stable RAG session)."""
    tid = (instruction.thread_id or "").strip()
    if tid:
        return tid[:512]
    sid = (instruction.session_id or "").strip()
    if sid:
        return sid[:512]
    return "default"


def _extract_text_from_helpdesk_json(obj: Any) -> str:
    if obj is None:
        return ""
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, dict):
        for key in (
            "response",
            "answer",
            "message",
            "reply",
            "content",
            "text",
            "output",
            "result",
        ):
            v = obj.get(key)
            if v is not None and isinstance(v, str) and v.strip():
                return v.strip()
        d = obj.get("data")
        if isinstance(d, str) and d.strip():
            return d.strip()
        if isinstance(d, dict):
            t = _extract_text_from_helpdesk_json(d)
            if t:
                return t
    return ""


def _call_helpdesk_qa_service(
    instruction: ChatInstruction,
    user_text: str,
    history: List[dict],
) -> str:
    """POST JSON to the NSE helpdesk FastAPI app.

    Matches ``api/models/schemas.ChatRequest`` (nse-helpdesk-chatbot):

    - ``query`` — user message (required).
    - ``session_id`` — from ``_nse_helpdesk_session_id`` (thread id preferred).
    - ``filters`` — optional; merged from ``APEX_HELPDESK_QA_FILTERS_JSON`` when set.
    - ``department_qa`` — optional ``list[str]``; forwarded from ``ChatInstruction.department_qa``
      (Next.js ``department_qa``): department **display names** (e.g. ``["Surveillance"]``) or ``["all"]``.
      The helpdesk service maps names to ``circular_ids`` for retrieval.

    Legacy multi-field payloads (hint, login_id, …) require ``APEX_HELPDESK_QA_LEGACY_PAYLOAD=1``
    and are **not** compatible with the stock NSE ``ChatRequest`` schema.
    """
    base = _helpdesk_qa_base_url()
    path = _helpdesk_qa_path()
    url = f"{base}{path}"
    query_text = user_text if isinstance(user_text, str) else str(user_text or "")
    session_hd = _nse_helpdesk_session_id(instruction)
    legacy = (os.environ.get("APEX_HELPDESK_QA_LEGACY_PAYLOAD") or "").strip().lower() in (
        "1",
        "true",
        "yes",
    )

    if legacy:
        include_hist = (os.environ.get("APEX_HELPDESK_QA_INCLUDE_HISTORY", "") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        msg_key = (os.environ.get("APEX_HELPDESK_QA_REQUEST_MESSAGE_KEY") or "query").strip() or "query"
        payload = {
            "hint": "helpdesk_qa",
            "session_id": session_hd,
            "thread_id": (instruction.thread_id or "").strip() or session_hd,
            "login_id": instruction.login_id or "",
        }
        payload[msg_key] = query_text
        if include_hist and history:
            payload["history"] = [
                {"role": h.get("role"), "content": (h.get("content") or "")[:8000]}
                for h in history[-12:]
            ]
        dept_legacy = getattr(instruction, "department_qa", None) or []
        if dept_legacy:
            dq_l = [str(x).strip() for x in dept_legacy if str(x).strip()]
            if dq_l:
                payload["department_qa"] = dq_l
    else:
        payload = {
            "query": query_text,
            "session_id": session_hd,
        }
        filters_merged: Dict[str, Any] = {}
        filters_raw = (os.environ.get("APEX_HELPDESK_QA_FILTERS_JSON") or "").strip()
        if filters_raw:
            try:
                filt = json.loads(filters_raw)
                if isinstance(filt, dict):
                    filters_merged.update(filt)
            except json.JSONDecodeError:
                logger.warning("APEX_HELPDESK_QA_FILTERS_JSON is not valid JSON; omitting env filters")
        if filters_merged:
            payload["filters"] = filters_merged
        dept_list = getattr(instruction, "department_qa", None) or []
        if dept_list:
            dq_top = [str(x).strip() for x in dept_list if str(x).strip()]
            if dq_top:
                payload["department_qa"] = dq_top
        doc_list = getattr(instruction, "document_qa", None) or []
        if doc_list:
            dqa_top = [str(x).strip() for x in doc_list if str(x).strip()]
            if dqa_top:
                payload["document_qa"] = dqa_top
        schema_list = getattr(instruction, "qa_schemas", None) or []
        if schema_list:
            sq_top = [str(x).strip() for x in schema_list if str(x).strip()]
            if sq_top:
                payload["qa_schemas"] = sq_top

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    timeout = float((os.environ.get("APEX_HELPDESK_QA_TIMEOUT_S") or "120").strip() or "120")
    status = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            status = int(getattr(resp, "status", 200) or 200)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace") if e.fp else str(e)
        return (
            f"[ERROR] Helpdesk Q&A service returned HTTP {e.code}. "
            f"Check APEX_HELPDESK_QA_BASE, APEX_HELPDESK_QA_PATH, and the app on the helpdesk server.\n"
            f"Details: {raw[:800]}"
        )
    except urllib.error.URLError as e:
        return (
            "[ERROR] Could not reach Helpdesk Q&A service at "
            f"{base} (is `uvicorn api.main:app --port 8002` running?). {e}"
        )
    except Exception as e:
        return f"[ERROR] Helpdesk Q&A request failed: {e}"

    text = ""
    try:
        parsed = json.loads(raw)
        text = _extract_text_from_helpdesk_json(parsed)
    except (json.JSONDecodeError, TypeError, ValueError):
        text = ""
    if not text and isinstance(raw, str) and raw.strip():
        text = _extract_text_from_helpdesk_json(raw.strip())
    if text:
        return text
    t = (raw or "").strip()
    if t:
        return t[:20000]
    if status and status not in (200, 201):
        return f"[ERROR] Helpdesk Q&A: empty body (HTTP {status})"
    return "[ERROR] Helpdesk Q&A returned an empty response."

