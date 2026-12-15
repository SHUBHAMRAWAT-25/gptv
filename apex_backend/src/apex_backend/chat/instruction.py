"""Chat instruction parsing and routing heuristics (PPT, MoM, Excel/PDF)."""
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

def _wants_excel_terms_in_pdf(user_text: str) -> bool:
    """Detect 'search Excel values / items in PDF' style questions (deterministic tool path)."""
    q = (user_text or "").lower()
    if not q:
        return False
    has_excel = any(
        x in q for x in ("excel", "xlsx", "spreadsheet", "workbook", ".xlsx")
    )
    has_pdf = "pdf" in q
    if not (has_excel and has_pdf):
        return False
    return any(
        x in q
        for x in (
            "search",
            "find",
            "locate",
            "match",
            "each",
            "every",
            "items",
            "item",
            "row",
            "rows",
            "column",
            "page",
            "pages",
            "where",
            "appear",
            "in pdf",
            "in the pdf",
        )
    )


SLIDE_INTENT_PATTERN = re.compile(
    r"("
    r"\b(?:on\s+)?(?:the\s+)?(?:slide|page)\s*#?\s*\d+\b|"
    r"\b(?:on\s+)?(?:the\s+)?\d+(?:st|nd|rd|th)\s+(?:slide|page)\b|"
    r"\b(?:on\s+)?(?:the\s+)?(?:first|last|second|third|fourth|fifth|next|previous)\s+(?:slide|page)\b|"
    r"\b(?:add|insert|append|create|put)\s+(?:a\s+|an\s+)?(?:new\s+|extra\s+)?(?:slide|page)\b|"
    r"\b(?:remove|delete|drop|cut)\s+(?:the\s+)?(?:slide|page)\b|"
    r"\b(?:replace|change|update|enrich|deepen|expand|modify|edit|rewrite)\s+(?:the\s+)?(?:slide|page|deck|presentation)\b|"
    r"\b(?:swap|reorder|move)\s+(?:the\s+)?(?:slide|page)\b|"
    r"\b(?:in|for|to)\s+(?:the\s+)?(?:deck|presentation|slides|powerpoint)\b|"
    r"\b(?:make|convert)\s+(?:this|the|slide\s*\d+|it)\s+(?:into\s+)?(?:a\s+)?(?:chart|table|donut|cards?|swot|comparison|timeline|kpi|flow)\b|"
    r"\b(?:make\s+it|make\s+the\s+deck)\s+(?:shorter|longer|more\s+detailed|concise)\b|"
    r"\b(?:change|switch|update)\s+(?:the\s+)?(?:theme|template|color|palette|styling|layout)\b|"
    r"\b(?:add|include)\s+(?:speaker\s+)?notes\b|"
    r"\b(?:add|change|update)\s+footer\b|"
    r"\b(?:download|export|save|get)\s+(?:the\s+)?(?:ppt|pptx|deck|presentation|slides)\b|"
    r"\bundo\s*(?:last\s+change)?\b|"
    r"\b(?:restore|revert\s+to)\s+version\b"
    r")",
    re.IGNORECASE,
)

NON_PPT_INTENTS = re.compile(
    r"("
    r"^\s*(?:hi|hello|hey|greetings|howdy|good\s+(?:morning|afternoon|evening))\b|"
    r"^\s*(?:thanks|thank\s+you|thx|cool|great|awesome|okay|ok|got\s+it)\b|"
    r"\b(?:debug|traceback|syntaxerror|nameerror|typeerror|attributeerror|exception)\b|"
    r"\b(?:write|code|script|function|def\s+|class\s+|import\s+|select\s+.+from|sql\s+query)\b"
    r")",
    re.IGNORECASE,
)


def _wants_ppt_generation(
    user_text: str,
    mode_hint: str = "",
    action_hint: str = "",
    store: Optional[FileStore] = None,
) -> bool:
    """Run the PPT pipeline when ``mode=ppt``, or when explicit slide operations / presentation
    requests are detected.
    
    Dynamic User State Routing:
    - Never lock the user into PPT mode when they ask general questions, write code, or switch topics,
      even if an active deck exists in the thread.
    - Only route to PPT when:
      1) mode is explicitly "ppt", OR
      2) user requests a new deck creation, OR
      3) a pending PPT confirmation query is awaiting reply, OR
      4) active deck exists AND the message specifically targets slide modifications, extra data,
         layout changes, additions, or deck-level controls.
    """
    _ = action_hint
    mode_clean = (mode_hint or "").strip().lower()
    ut = (user_text or "").strip().lower()

    if mode_clean == "ppt":
        return True

    # 1. Explicit presentation creation requests
    if re.search(r"\b(generate|make|create|build|draft)\b.*\b(ppt|pptx|powerpoint|presentation|slide\s*deck|slides)\b", ut):
        return True
    if re.search(r"\b\d+[\s-]slide\b", ut) and any(w in ut for w in ("presentation", "deck", "ppt", "review", "roadmap", "overview")):
        return True

    # 2. Inspect session for active deck or pending queries
    if store is not None:
        sess = getattr(store, "_apex_ppt_session", None)
        if sess is not None:
            # If the system asked a clarification/data question in the previous turn
            pending = getattr(sess, "pending_ppt_query", None)
            if pending:
                if re.search(r"^\s*(cancel|stop|nevermind|forget it|exit|abort)\b", ut):
                    sess.pending_ppt_query = None
                    return False
                return True

            # If there is an active deck in this thread:
            has_deck = getattr(sess, "has_active_deck", lambda: False)()
            if has_deck:
                # Dynamic User State Check:
                # If user is asking coding questions, debugging, greetings, or general chat, DO NOT hijack!
                if NON_PPT_INTENTS.search(user_text) and not SLIDE_INTENT_PATTERN.search(user_text):
                    return False

                # If the user specifically instructs slide operations or deck adjustments:
                if SLIDE_INTENT_PATTERN.search(user_text):
                    return True

    return False


def _wants_mom_generation(instruction: ChatInstruction, store: FileStore) -> bool:
    """Detect if the frontend requested meeting notes (MOM) and a DOCX is attached."""
    hint = (instruction.hint or "").strip()
    if "CONTROL_KEY-mom" in hint:
        # Only when docx is attached (as per user requirement)
        return any(k.lower().endswith(".docx") for k in store.word_files.keys())
    return False


def _run_excel_pdf_prefetch(store) -> Optional[str]:
    """Run grounded Excel→PDF search; returns tool output string or None on failure."""
    from apex_backend.libs.tools import run_tool

    raw = run_tool("excel_pdf_find_terms", {}, store)
    if not raw or raw.startswith("[ERROR]"):
        return None
    return raw


def _format_excel_pdf_prefetch_answer(raw: str) -> str:
    """Wrap tool markdown with a short intro; body is produced by excel_pdf_find_terms."""
    return (
        "> **Method:** Each value is read from your spreadsheet column, then searched as plain text in the "
        "PDF’s extracted layer (same as `pdf_search`). Short codes (e.g. CIN, DIN) may match many pages.\n\n"
        f"{raw}\n"
    )


class _SkipIngest(Exception):
    """Control flow: a blocked turn is not ingested into episodic memory."""


def _shield_block(text):
    """Research / deck / MoM text with a block marker anywhere in it (a sub-call
    the gateway refused) is replaced by the governance message: the marker and
    the half-report around it must never reach the person."""
    return friendly_block_message(text) if contains_block(text) else text


def _code_policy_refusal_result() -> dict:
    """run_agent-shaped result for a request refused by the no-code-generation policy."""
    return {
        "answer": code_policy.REFUSAL_MESSAGE,
        "tool_calls": [],
        "confidence": 1.0,
        "confidence_label": "Policy",
        "unverified": [],
        "followup_questions": [],
        "excel_bytes": None,
        "excel_filename": None,
        "pdf_bytes": None,
        "thinking_steps": [],
        "reflections": [],
        "code_policy_blocked": True,
    }


def _scrub_code_from_result(result: Any) -> Any:
    """Remove fenced code from the answer/report saved to history and Redis (the stream itself is
    already filtered by CodeBlockingQueue)."""
    if not code_policy.is_enabled() or not isinstance(result, dict):
        return result
    for key in ("answer", "report"):
        val = result.get(key)
        if isinstance(val, str):
            cleaned, removed = code_policy.strip_code_blocks(val)
            if removed:
                result[key] = cleaned
                result["code_removed_by_policy"] = True
    return result


def _strip_spurious_attachment_markers(text: str) -> str:
    """Remove attachment footers when no files are in scope (legacy proxies, copy-paste, or old server injection)."""
    if not (text or "").strip():
        return text or ""
    t = text
    t = re.sub(
        r"\n\n\[User has attached/uploaded these files:.*?\]\s*$",
        "",
        t,
        flags=re.DOTALL,
    )
    t = re.sub(r"\n\[Attached:.*?\]\s*$", "", t, flags=re.DOTALL)
    return t.strip()


def _explicit_files_in_request(instruction: ChatInstruction) -> bool:
    """True when this request references uploads (ids in `context` or inline file on the message)."""
    ctx = instruction.context
    if isinstance(ctx, list) and any(isinstance(x, str) and x.strip() for x in ctx):
        return True
    if isinstance(ctx, str) and ctx.strip():
        return True
    ck = instruction.message.content_key
    if ck and getattr(ck, "filename", None):
        return True
    return False


def _research_file_store(session_store: FileStore, instruction: ChatInstruction) -> FileStore:
    """Research should use session uploads only when this turn references them; otherwise synthesize from the question alone."""
    if _explicit_files_in_request(instruction):
        return session_store
    return FileStore()


def _collect_attached_images(store: FileStore, attached_files: list[str]) -> list[dict]:
    """Resolve attached filenames to raw image bytes from session store."""
    if not attached_files:
        return []
    out = []
    for fname in attached_files:
        data = store.raw_bytes.get(fname)
        if not data:
            continue
        lower = fname.lower()
        if lower.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
            out.append({"name": fname, "bytes": data})
    return out


def _image_filenames_in_session_store(store: FileStore) -> list[str]:
    """Return image-like keys still present in ``store.raw_bytes`` (session uploads)."""
    raw = getattr(store, "raw_bytes", None) or {}
    out: list[str] = []
    for fname in raw.keys():
        low = str(fname).lower()
        if low.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
            out.append(str(fname))
    return out


def _parse_frontend_body(body: dict) -> ChatInstruction:
    """Convert the apex-ashish frontend payload to a ChatInstruction.

    FileStore is keyed by (login_id, session_id). Upload uses ?session_id= on
    POST /infra/uploadfile — that value MUST match the session_id we use here,
    otherwise uploaded bytes are in a different bucket than run_agent() reads.

    The Next.js route sends a stable ``session_id`` (e.g. JWT jti) plus per-chat
    ``chat_id``. We keep **session_id** for FileStore + stream ACL, and set
    **thread_id** from **chat_id** when present so new chats do not append to
    the previous conversation in Redis/session history.
    """
    def _id_str(v) -> str:
        if v is None:
            return ""
        return str(v).strip()

    raw_sess = _id_str(body.get("session_id"))
    raw_chat = _id_str(body.get("chat_id"))
    session_id = raw_sess or raw_chat or str(uuid4())
    thread_id = raw_chat or session_id

    raw_msg = body.get("message")
    top_mid = body.get("message_id")
    if isinstance(raw_msg, dict):
        text = str(raw_msg.get("text") or "")
        mid = str(raw_msg.get("message_id") or top_mid or uuid4())
    elif isinstance(raw_msg, str):
        text = raw_msg
        mid = str(top_mid or uuid4())
    else:
        text = ""
        mid = str(top_mid or uuid4())

    def _norm_department_qa(raw: Any) -> Optional[List[str]]:
        if raw is None:
            return None
        if isinstance(raw, str):
            s = raw.strip()
            return [s] if s else None
        if isinstance(raw, list):
            out = [str(x).strip() for x in raw if x is not None and str(x).strip()]
            return out or None
        return None

    return ChatInstruction(
        # No "default_user" fallback: a shared id would mix users' profiles.
        login_id=body.get("user") or "",
        session_id=session_id,
        thread_id=thread_id,
        message=Message(
            message_id=mid,
            text=text,
            role="user",
            time_stamp=time.time(),
        ),
        context=body.get("files"),
        hint=body.get("action"),
        mode=body.get("mode", "chat"),
        detailed=body.get("detailed", False),
        tool_id=body.get("tool_id"),
        department_qa=_norm_department_qa(body.get("department_qa")),
        document_qa=_norm_department_qa(body.get("document_qa")),
        qa_schemas=_norm_department_qa(body.get("qa_schemas")),
        temporary_chat=body.get("temporary_chat", body.get("isTemporaryChat", False)),
        is_new_conversation=body.get("is_new_conversation", False),
        ppt_options=_parse_ppt_options(body.get("ppt_options")),
    )


def _parse_ppt_options(raw: Any) -> Optional[PptOptions]:
    """Presentation-wizard options from the frontend; malformed input means "no options", not a 422."""
    if not isinstance(raw, dict):
        return None
    try:
        return PptOptions(**raw)
    except Exception as exc:
        logger.warning("[APEX chat] ignoring invalid ppt_options: %s", exc)
        return None
