"""Episodic memory helpers for chat turns."""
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

def _get_memory_manager() -> Optional[Any]:
    """Get MemoryManager from FastAPI app state (lazy import avoids circular deps)."""
    try:
        from apex_backend.main import _memory_manager  # type: ignore
        return _memory_manager
    except Exception:
        return None


def _build_memory_context_sync(
    login_id: str,
    query_text: str,
    exclude_conversation_id: Optional[str],
    include_profile: bool = True,
) -> Optional[str]:
    """Build the full memory context (persona facts + relevant episodic
    memories) synchronously (runs in background thread).

    Uses MemoryManager.run_coroutine_threadsafe to execute
    build_memory_context on MemoryManager's own event loop rather than
    asyncio.run() (which would spin up a new throwaway loop per call here -
    unsafe, since qdrant_client/embeddings_client's httpx.AsyncClient
    instances are bound to the loop MemoryManager started on). Follows
    ADR-04 graceful degradation - returns None (i.e. "inject nothing, send
    the prompt as-is") on any failure or timeout, same as when no relevant
    memory exists.
    """
    mm = _get_memory_manager()
    if not mm or not hasattr(mm, 'build_memory_context'):
        return None

    try:
        return mm.run_coroutine_threadsafe(
            mm.build_memory_context(
                login_id=login_id,
                query_text=query_text,
                exclude_conversation_id=exclude_conversation_id,
                include_profile=include_profile,
            ),
            timeout=mm.config.memory_retrieval_timeout_s,
        )
    except Exception as exc:
        logger.warning(
            "[APEX chat] episodic memory context build failed: %s", exc
        )
        return None


def _bind_past_conversation_search(
    login_id: str,
    conversation_id: str,
    profile_access: bool,
    temporary_chat: bool,
) -> Optional[Any]:
    """Offer the past-conversation search for this turn (episodic_memory/turn_search.py).

    Same access rule as the user profile: only for a verified identity
    (profile_access), never in a temporary chat. The search is tied to this
    login and conversation; the model supplies only the search words.
    Returns the binding token, or None when the search is not offered.
    """
    if temporary_chat or not profile_access or not (login_id or "").strip():
        return None
    mm = _get_memory_manager()
    if not mm or not getattr(getattr(mm, "config", None), "raw_turn_search_enabled", False):
        return None
    from apex_backend.episodic_memory import turn_search

    timeout = max(10, int(getattr(mm.config, "memory_retrieval_timeout_s", 2)))

    def searcher(query: str) -> str:
        return mm.run_coroutine_threadsafe(
            mm.search_raw_turns(login_id, query, conversation_id), timeout=timeout,
        )

    return turn_search.bind(searcher)


def _ingest_turn_sync(
    login_id: str,
    conversation_id: str,
    human_message: str,
    ai_message: str,
    model_name: Optional[str] = None,
    has_unanalyzed_attachments: bool = False,
    confidence: Optional[float] = None,
    temporary_chat: bool = False,
    update_profile: bool = True,
) -> None:
    """Ingest a chat turn into episodic memory synchronously (runs in background thread).

    Uses MemoryManager.run_coroutine_threadsafe to execute ingest_turn on
    MemoryManager's own event loop rather than asyncio.run() - see
    _build_memory_context_sync for why a per-call throwaway loop is unsafe
    here. Follows ADR-04 graceful degradation - silently ignores failures
    so ingestion never blocks chat.

    has_unanalyzed_attachments/confidence let MemoryManager skip summarizing
    turns whose "analysis" the agent likely fabricated (see call site).
    temporary_chat prevents any storage when True.
    """
    logger.info(
        "=== CHAT INGEST_TURN_SYNC STARTED ===",
        extra={
            "login_id": login_id,
            "conversation_id": conversation_id,
            "human_message_length": len(human_message),
            "ai_message_length": len(ai_message),
            "model_name": model_name,
            "has_unanalyzed_attachments": has_unanalyzed_attachments,
            "confidence": confidence,
            "temporary_chat": temporary_chat
        }
    )

    # Skip ingestion entirely if temporary chat mode is enabled
    if temporary_chat:
        logger.info(
            "=== CHAT INGEST_TURN_SYNC SKIPPED: TEMPORARY CHAT MODE ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id
            }
        )
        return

    mm = _get_memory_manager()
    if not mm or not hasattr(mm, 'ingest_turn'):
        logger.warning(
            "=== CHAT INGEST_TURN_SYNC SKIPPED: MEMORY_MANAGER NOT AVAILABLE ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id
            }
        )
        return

    try:
        logger.info(
            "=== CHAT CALLING MEMORY_MANAGER INGEST_TURN ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id
            }
        )
        mm.run_coroutine_threadsafe(
            mm.ingest_turn(
                login_id=login_id,
                conversation_id=conversation_id,
                human_message=human_message,
                ai_message=ai_message,
                model_name=model_name,
                has_unanalyzed_attachments=has_unanalyzed_attachments,
                confidence=confidence,
                background=False,
                update_profile=update_profile,
            ),
            timeout=10.0,
        )
        logger.info(
            "=== CHAT INGEST_TURN_SYNC SUCCESSFUL ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id
            }
        )
    except Exception as exc:
        logger.error(
            "=== CHAT INGEST_TURN_SYNC FAILED ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "error": str(exc),
                "exception_type": type(exc).__name__
            },
            exc_info=True
        )

