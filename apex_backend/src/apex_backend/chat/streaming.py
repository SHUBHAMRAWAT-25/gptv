"""SSE emission helpers and Redis stream proxy."""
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

class RedisStreamProxy:
    def __init__(self, request_id: str):
        self.request_id = request_id

    def put(self, item):
        if item is None:
            redis_store.set_chat_stream_done(self.request_id, has_error=False)
        else:
            event_type, data = item
            # We also ensure the status is 'error' if it's the friendly error fallback
            if event_type == "answer" and isinstance(data, dict) and "Something went wrong" in str(data.get("content", "")):
                 redis_store.set_chat_stream_done(self.request_id, has_error=True)
            redis_store.append_chat_stream(self.request_id, {"type": event_type, "data": data})

def _user_friendly_error(raw_answer: str) -> str:
    """FIX 3.1 — Map internal [ERROR] strings to clean user-facing messages.

    The LLM client returns strings beginning with '[ERROR]' on API failures.
    These must never reach the chat window verbatim — they leak infrastructure
    details (API key counts, Groq-specific wording, etc.).
    """
    if not raw_answer:
        return raw_answer

    # Handle guardrail blocked responses (403 from LLM)
    if raw_answer.startswith("[GUARDRAIL_BLOCKED]"):
        # Category-aware (pii / secret / toxicity get a specific hint; everything
        # else the standard governance text). See guardrail_blocks.py.
        return friendly_block_message(raw_answer)

    if not raw_answer.startswith("[ERROR]"):
        return raw_answer

    # Classify and map to a friendly message
    low = raw_answer.lower()
    if "429" in raw_answer or "too many requests" in low or "rate limit" in low:
        return (
            "I'm currently experiencing high demand and need a moment to recover. "
            "**Please try again in 30–60 seconds.** "
            "If this keeps happening, try breaking your question into smaller parts."
        )
    if "413" in raw_answer or "payload too large" in low:
        return (
            "Your request is too large for me to process in one step. "
            "**Try uploading a smaller file**, or ask about a specific section or page range "
            "rather than the entire document."
        )
    if "timeout" in low or "timed out" in low:
        return (
            "The request took too long to complete. "
            "**Please try again** — complex documents sometimes need a retry. "
            "If the issue persists, try asking a more focused question."
        )
    if "connect" in low or "cannot connect" in low:
        return (
            "I'm having trouble reaching the AI service right now. "
            "**Please wait a moment and try again.** "
            "This is usually a temporary network issue."
        )
    if "401" in raw_answer or "403" in raw_answer or "auth" in low:
        return (
            "There is a configuration issue preventing me from responding right now. "
            "Please contact your administrator."
        )
    # Generic fallback
    return (
        "Something went wrong while processing your request. "
        "**Please try again** — if the problem persists, try rephrasing your question."
    )


def _emit_agent_result(result: dict, q: queue.Queue):
    """Push final agent results as SSE events.

    Note: Answer enhancement for short answers is now handled inside
    _build_result() in universal_agent.py where it has access to the
    full observations data.
    """
    answer = result.get("answer", "")
    # FIX 3.1 — Map [ERROR] strings to user-friendly messages before emission
    answer = _user_friendly_error(answer)
    logger.info(
        "[APEX chat] _emit_agent_result answer_len=%s followups=%s",
        len(answer or ""),
        len(result.get("followup_questions") or []),
    )

    # Authoritative answer (replaces streamed tokens)
    q.put(("answer", {"content": answer}))

    # Artifacts
    excel_bytes = result.get("excel_bytes")
    if excel_bytes:
        fname = result.get("excel_filename", "output.xlsx")
        did = artifact_store.save(excel_bytes, fname)
        q.put(("artifact", {"type": "excel", "filename": fname, "download_id": did}))

    pdf_bytes = result.get("pdf_bytes")
    if pdf_bytes:
        did = artifact_store.save(pdf_bytes, "report.pdf")
        q.put(("artifact", {"type": "pdf", "filename": "report.pdf", "download_id": did}))

    ppt_bytes = result.get("ppt_bytes")
    if ppt_bytes:
        pf = result.get("ppt_filename", "presentation.pptx")
        did = artifact_store.save(ppt_bytes, pf)
        q.put(("artifact", {"type": "ppt", "filename": pf, "download_id": did}))

    # FIX 5: Emit label alongside raw score so frontend can show a human-readable badge.
    q.put(("confidence", {
        "score": result.get("confidence", 1.0),
        "label": result.get("confidence_label", "Unverified"),
        "unverified": result.get("unverified", []),
    }))

    # Follow-up questions (may have already been emitted via callback)
    followups = result.get("followup_questions", [])
    if followups:
        q.put(("followup", {"questions": followups}))


async def _sse_generator(q: queue.Queue):
    """Async generator that reads from the thread-safe queue and yields SSE strings."""
    loop = asyncio.get_event_loop()
    while True:
        item = await loop.run_in_executor(None, q.get)
        if item is None:
            yield format_sse("done", {})
            break
        event_type, data = item
        yield format_sse(event_type, data)
