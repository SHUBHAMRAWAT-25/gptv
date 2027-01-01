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
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.auth.jwt_auth import is_auth_enabled, verify_jwt
from app.core.auth.user_validation import validate_user
from app.core.logging.structured_logging import get_logger, request_id_var

from app.models import ChatInstruction, Message, PptOptions
from app.features.chat.sse import format_sse
from app.features.memory.config import profile_smart_update_enabled, reliable_recall_enabled
from app.features.memory.recall import service as recall_service
from app.shared.session_manager import session_manager
from app.shared.storage.artifact_store import artifact_store
from app.shared import redis_store

from app.features.chat.agent import run_agent, AgentCallbacks
from app.features.chat.tools import FileStore, TOOLS, summarize_pdf_via_service
from app.features.pdf_summarizer import (
    SummarizerError,
    SummarizerUnavailable,
    attached_pdf_names,
    build_followup_context,
    wants_pdf_summary,
)
from app.shared.llm import summarize_images, set_apex_turn, reset_apex_turn
from app.core.guardrail_blocks import (
    GuardrailBlockedError,
    WITHHELD_HISTORY_TEXT,
    blocked_category,
    contains_block,
    friendly_block_message,
    is_blocked,
)
from app.core import code_generation_policy as code_policy
from app.features.memory.search import conversation_consent, past_context

from app.features.chat.agent.intent_prompts import intent_instruction_from_hint
from app.core.logging.api_logger import log_image_summary, log_helpdesk_chatbot
from app.core.audit.database_audit import log_feature_access

logger = get_logger("apex.routes_chat")

def _get_memory_manager() -> Optional[Any]:
    """The running MemoryManager, set by main._lifespan (None before startup)."""
    from app.features.memory.runtime import get_memory_manager

    return get_memory_manager()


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
    consented: bool = False,
    agreed_words: Optional[str] = None,
) -> Optional[Any]:
    """Offer the past-conversation search for this turn (episodic_memory/turn_search.py).

    Same access rule as the user profile: only for a verified identity
    (profile_access), never in a temporary chat; and only when the user
    agreed to use their earlier conversations (consented, see
    _past_context_reply_sync / _past_context_offer_sync). The search is tied
    to this login and conversation; the model supplies only the search words
    (agreed_words: those of the search offer the user agreed to).
    Returns the binding token, or None when the search is not offered.
    """
    if not consented or temporary_chat or not profile_access or not (login_id or "").strip():
        return None
    mm = _get_memory_manager()
    if not mm or not getattr(getattr(mm, "config", None), "raw_turn_search_enabled", False):
        return None
    from app.features.memory.search import turn_search

    timeout = max(10, int(getattr(mm.config, "memory_retrieval_timeout_s", 2)))

    def searcher(query: str) -> str:
        return mm.run_coroutine_threadsafe(
            mm.search_raw_turns(login_id, query, conversation_id), timeout=timeout,
        )

    return turn_search.bind(searcher, agreed_words)


# ── Earlier conversations: ask the user first (episodic_memory/past_context.py) ──


@dataclass
class PastContextTurn:
    """What one chat turn does with the user's earlier conversations."""

    ask: Optional[str] = None             # end the turn with this question to the user
    query: Optional[str] = None           # a reply to an offer: answer this question instead
    reply_text: str = ""                  # the user's message itself (kept in the chat history)
    offer_question: Optional[str] = None  # the question that reply answers
    summaries: List[Dict[str, Any]] = field(default_factory=list)  # agreed summaries to inject
    allow_search: bool = False            # past-conversation search may run this turn
    search_words: Optional[str] = None    # words of the search offer the user agreed to
    restore: Dict[str, Any] = field(default_factory=dict)  # request settings of the offer turn


def _llm_chat(*args: Any, **kwargs: Any) -> str:
    from app.shared.llm import chat

    return chat(*args, **kwargs)


def _llm_failed(reply: Any) -> bool:
    return is_blocked(reply) or str(reply or "").startswith("[ERROR]")


def _consent_store(config: Any) -> past_context.ConsentStore:
    return past_context.ConsentStore(
        redis_store.get_redis,
        offer_ttl_s=int(getattr(config, "past_context_offer_ttl_s", 86400)),
        choice_ttl_s=int(getattr(config, "past_context_choice_ttl_s", 2592000)),
    )


def _past_context_setup(
    login_id: str, profile_access: bool, temporary_chat: bool
) -> Optional["tuple[Any, past_context.ConsentStore]"]:
    """(MemoryManager, ConsentStore) when earlier conversations may be offered, else None.

    Same access rule as the user profile: a verified identity, never in a
    temporary chat.
    """
    if temporary_chat or not profile_access or not (login_id or "").strip():
        return None
    mm = _get_memory_manager()
    config = getattr(mm, "config", None)
    if not mm or not getattr(config, "past_context_offer_enabled", False):
        return None
    return mm, _consent_store(config)


def _memory_timeout(mm: Any) -> int:
    return max(10, int(getattr(mm.config, "memory_retrieval_timeout_s", 2)))


def _past_context_reply_sync(
    login_id: str,
    conversation_id: str,
    message: str,
    profile_access: bool,
    temporary_chat: bool,
) -> Optional[PastContextTurn]:
    """Handle a reply to an open offer to use earlier conversations.

    None when there is no open offer or the message does not answer it (the
    offer is then dropped and the message handled as usual). Otherwise
    PastContextTurn with ask (the reply was unsure: ask once more) or with
    query, the original question to answer now: with the offered summaries,
    loaded now, and the past-conversation search on "yes"; without either
    on "no".
    """
    setup = _past_context_setup(login_id, profile_access, temporary_chat)
    if setup is None:
        return None
    mm, store = setup
    try:
        offer = store.take_offer(login_id, conversation_id)
    except Exception as exc:
        logger.warning("[PAST_CONTEXT] could not read the open offer: %s", exc)
        return None
    if offer is None:
        return None

    label = past_context.classify_reply(message, offer.question, _llm_chat, _llm_failed)
    logger.info(
        "[PAST_CONTEXT] reply to offer login=%s conversation=%s: %s (summaries=%d search=%s)",
        login_id, conversation_id, label, len(offer.summary_ids), bool(offer.search_words),
    )
    if label == past_context.UNSURE:
        try:
            store.save_offer(login_id, conversation_id, offer)
            return PastContextTurn(ask=past_context.UNSURE_QUESTION, reply_text=message)
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] could not keep the offer open: %s", exc)
            return None
    if label not in (past_context.YES, past_context.NO):
        return None

    agreed = label == past_context.YES
    turn = PastContextTurn(
        query=past_context.question_to_answer(offer, message),
        reply_text=message,
        offer_question=offer.question,
        restore={"hint": offer.hint, "mode": offer.mode, "detailed": offer.detailed},
    )
    if agreed:
        tokens = {past_context.summary_token(i) for i in offer.summary_ids}
        if offer.search_words:
            tokens.add(past_context.SEARCH_GRANT)
    else:
        tokens = offer.tokens()
    try:
        store.remember("granted" if agreed else "declined", login_id, conversation_id, tokens)
    except Exception as exc:
        logger.warning("[PAST_CONTEXT] could not record the user's answer: %s", exc)
    if not agreed:
        return turn

    turn.allow_search = True
    turn.search_words = offer.search_words
    if offer.summary_ids:
        try:
            turn.summaries = mm.run_coroutine_threadsafe(
                mm.load_conversation_summaries(login_id, offer.summary_ids),
                timeout=_memory_timeout(mm),
            ) or []
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] could not load the agreed summaries: %s", exc)
    return turn


# ── One consent per conversation (search/conversation_consent.py) ──
# Used instead of _past_context_reply_sync / _past_context_offer_sync while
# PAST_CONTEXT_CONVERSATION_CONSENT_ENABLED is on.


def _conversation_consent_enabled() -> bool:
    config = getattr(_get_memory_manager(), "config", None)
    return bool(getattr(config, "past_context_conversation_consent_enabled", False))


def _conversation_consent_services(
    login_id: str, conversation_id: str, profile_access: bool, temporary_chat: bool
) -> Optional[conversation_consent.Services]:
    """None when earlier chats may not be used at all (same access rule as the profile)."""
    setup = _past_context_setup(login_id, profile_access, temporary_chat)
    if setup is None:
        return None
    mm, _store = setup
    timeout = _memory_timeout(mm)
    recall = None
    if reliable_recall_enabled():
        recall = recall_service.Recall(
            by_keywords=lambda message: mm.run_coroutine_threadsafe(
                mm.find_past_chats_by_keywords(login_id, message, conversation_id), timeout=timeout) or [],
            mark_failed=lambda message: mm.failed_recalls.add(login_id, conversation_id, message),
        )
    return conversation_consent.Services(
        recall=recall,
        store=conversation_consent.ConversationConsentStore(
            redis_store.get_redis, int(getattr(mm.config, "past_context_choice_ttl_s", 2592000))),
        search=lambda queries, in_use=(): mm.run_coroutine_threadsafe(
            mm.find_past_chats_by_meaning(login_id, queries, conversation_id, in_use), timeout=timeout),
        load=lambda ids: mm.run_coroutine_threadsafe(
            mm.load_conversation_summaries(login_id, ids), timeout=timeout) or [],
        chat=_llm_chat,
        is_failed=_llm_failed,
        ask_score=float(getattr(mm.config, "past_context_ask_similarity", 0.5)),
        details=lambda records, queries: mm.run_coroutine_threadsafe(
            mm.load_past_chat_details(login_id, records, queries), timeout=timeout),
    )


def _past_search_words(query: str, memory_context: str) -> Optional[str]:
    """The search decision (turn_search.DECISION_PROMPT): search words, or None."""
    from app.features.memory.search import turn_search

    memory = (memory_context or "")[: turn_search.DECISION_MEMORY_CHARS]
    try:
        reply = _llm_chat(
            [{"role": "system", "content": turn_search.DECISION_PROMPT},
             {"role": "user", "content":
              f"Memory context:\n{memory or '(none)'}\n\nLatest message: {query}"}],
            temperature=0.0, max_tokens=40, call_site="memory_search_decision",
        )
    except Exception as exc:
        logger.warning("[PAST_CONTEXT] search decision failed: %s", exc)
        return None
    if not reply or _llm_failed(reply):
        return None
    return turn_search.decision_words(reply)


def _past_context_offer_sync(
    login_id: str,
    conversation_id: str,
    query: str,
    profile_access: bool,
    temporary_chat: bool,
    memory_context: str = "",
    settings: Optional[Dict[str, Any]] = None,
    on_thinking: Optional[Any] = None,
) -> Optional[PastContextTurn]:
    """Decide whether to ask the user about using their earlier conversations.

    PastContextTurn.ask is set when an earlier conversation would genuinely
    help answer query and the user has not agreed to it yet in this
    conversation: the turn then ends with that question and the offer is
    kept for the next message. Summaries the user already agreed to in this
    conversation come back in .summaries when they help again, without
    asking. Never asks about what the user refused in this conversation.
    None when earlier conversations may not be offered at all.
    """
    setup = _past_context_setup(login_id, profile_access, temporary_chat)
    if setup is None or not (query or "").strip():
        return None
    mm, store = setup
    try:
        granted = store.recall("granted", login_id, conversation_id)
        declined = store.recall("declined", login_id, conversation_id)
    except Exception as exc:
        # Without Redis an answer could not be matched to its offer.
        logger.warning("[PAST_CONTEXT] consent state unavailable, not offering: %s", exc)
        return None

    turn = PastContextTurn(allow_search=past_context.SEARCH_GRANT in granted)
    settings = settings or {}

    def ask(question: str, summary_ids: List[str], search_words: Optional[str] = None) -> bool:
        offer = past_context.Offer(
            query=query, question=question, summary_ids=summary_ids,
            search_words=search_words, hint=settings.get("hint"), mode=settings.get("mode"),
            detailed=settings.get("detailed"), created_ms=past_context.now_ms(),
        )
        try:
            store.save_offer(login_id, conversation_id, offer)
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] could not save the offer, not asking: %s", exc)
            return False
        turn.ask = question
        logger.info(
            "[PAST_CONTEXT] asking login=%s conversation=%s summaries=%d search=%s",
            login_id, conversation_id, len(summary_ids), bool(search_words),
        )
        return True

    # 1. Summaries of earlier conversations: keyword prefilter, then the judge.
    try:
        candidates = mm.run_coroutine_threadsafe(
            mm.find_past_summary_candidates(
                login_id, query, conversation_id,
                exclude_ids=sorted(past_context.summary_ids_in(declined)),
            ),
            timeout=_memory_timeout(mm),
        ) or []
    except Exception as exc:
        logger.warning("[PAST_CONTEXT] candidate lookup failed: %s", exc)
        candidates = []
    if candidates:
        if on_thinking:
            on_thinking("Checking earlier conversations…")
        helpful, question = past_context.judge(query, candidates, _llm_chat, _llm_failed)
        if helpful:
            agreed_ids = past_context.summary_ids_in(granted)
            if all(r["conversation_id"] in agreed_ids for r in helpful):
                turn.summaries = helpful  # agreed to earlier in this conversation
                return turn
            if ask(question, [r["conversation_id"] for r in helpful]):
                return turn

    # 2. The user's earlier messages, for messages about the user.
    from app.features.memory.search import turn_search

    if (
        not turn.allow_search
        and getattr(mm.config, "raw_turn_search_enabled", False)
        and turn_search.mentions_user(query)
    ):
        words = _past_search_words(query, memory_context)
        if words and past_context.search_token(words) not in declined:
            try:
                hits = mm.run_coroutine_threadsafe(
                    mm.count_past_raw_turn_hits(login_id, words, conversation_id),
                    timeout=_memory_timeout(mm),
                )
            except Exception as exc:
                logger.warning("[PAST_CONTEXT] past-message check failed: %s", exc)
                hits = 0
            if hits:
                ask(past_context.SEARCH_QUESTION, [], search_words=words)
    return turn


def _drop_offer_exchange(
    history: List[Dict[str, Any]], questions: Sequence[Optional[str]]
) -> List[Dict[str, Any]]:
    """History without the trailing question(s) about earlier conversations.

    The model answers the original message (sent as this turn's user
    message), so the exchange that asked for consent is left out of what it
    sees; the stored chat history keeps it.
    """
    asked = {q for q in questions if q}
    out = list(history)
    while (
        len(out) >= 2
        and out[-1].get("role") == "assistant"
        and out[-1].get("content") in asked
        and out[-2].get("role") == "user"
    ):
        out = out[:-2]
    return out


def _past_context_question_result(question: str) -> dict:
    """run_agent-shaped result for a turn that only asks about earlier conversations."""
    return {
        "answer": question,
        "tool_calls": [],
        "confidence": 1.0,
        "confidence_label": "High",
        "unverified": [],
        "followup_questions": [],
        "excel_bytes": None,
        "excel_filename": None,
        "pdf_bytes": None,
        "thinking_steps": [],
        "reflections": [],
        "past_context_offer": True,
    }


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
    history: Optional[List[dict]] = None,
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
    history (the chat before this turn) is read only by the smart profile
    update (PROFILE_SMART_UPDATE_ENABLED).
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
        extra = {}
        if history and profile_smart_update_enabled():
            from app.features.memory.profile_update.service import previous_exchange

            before = previous_exchange(history)
            if before:
                extra["previous_exchange"] = before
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
                **extra,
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

