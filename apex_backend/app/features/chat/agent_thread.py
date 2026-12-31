"""Background agent thread for POST /chat."""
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

from app.core.auth.jwt_auth import is_auth_enabled, verify_jwt
from app.core.auth.user_validation import validate_user
from app.core.logging.structured_logging import get_logger, request_id_var

from app.models import ChatInstruction, Message, PptOptions
from app.features.chat.sse import format_sse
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
    is_pdf_summary_hint,
    wants_pdf_summary,
)
try:  # Knowledge Base (KNOWLEDGE_BASE_ENABLED, default off); light import, no side effects
    from app.features.knowledge_base.intent import wants_knowledge_base
except ImportError:  # pragma: no cover
    def wants_knowledge_base(_hint):  # type: ignore[misc]
        return False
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

from app.features.chat.agent.intent_prompts import intent_instruction_from_hint
from app.core.logging.api_logger import log_image_summary, log_helpdesk_chatbot
from app.core.audit.database_audit import log_feature_access

logger = get_logger("apex.routes_chat")

_CONTENT_ANALYSIS_TOOL_CATEGORIES = {"pdf", "excel", "word", "csv", "html", "code"}

from app.features.memory.chat_hooks import (
    _bind_past_conversation_search,
    _build_memory_context_sync,
    _conversation_consent_enabled,
    _conversation_consent_services,
    _drop_offer_exchange,
    _ingest_turn_sync,
    _past_context_offer_sync,
    _past_context_question_result,
    _past_context_reply_sync,
)
from app.features.memory.search import conversation_consent, past_context
from app.features.chat.helpdesk import _instruction_is_helpdesk_rag
from app.features.chat.instruction import (
    SLIDE_INTENT_PATTERN,
    NON_PPT_INTENTS,
    _code_policy_refusal_result,
    _collect_attached_images,
    _explicit_files_in_request,
    _format_excel_pdf_prefetch_answer,
    _image_filenames_in_session_store,
    _research_file_store,
    _run_excel_pdf_prefetch,
    _scrub_code_from_result,
    _shield_block,
    _strip_spurious_attachment_markers,
    _wants_excel_terms_in_pdf,
    _wants_mom_generation,
    _wants_ppt_generation,
)
from app.features.chat.streaming import _emit_agent_result
from app.features.chat.admission import _release_inflight_slot


def _ask_about_past_context(question: str, user_text: str, instruction: ChatInstruction, tid: str, q) -> None:
    """End the turn with a question about using earlier conversations.

    Saved to the chat history like any answer; not ingested into memory.
    """
    result = _past_context_question_result(question)
    _emit_agent_result(result, q)
    session_manager.append_history(instruction.login_id, tid, "user", user_text or "")
    session_manager.append_history(instruction.login_id, tid, "assistant", question)
    try:
        redis_store.save_chat_result(tid, instruction.message.message_id, result)
    except Exception:
        pass


def _past_context_offer_allowed(instruction: ChatInstruction) -> bool:
    """Plain chat messages only: not with files, the deck wizard or an image summary."""
    if _explicit_files_in_request(instruction) or getattr(instruction, "ppt_options", None):
        return False
    return (instruction.hint or "").strip().lower() != "image summary"


def _earlier_chats_allowed(instruction: ChatInstruction, store: FileStore) -> bool:
    """One consent per conversation: normal chat and file questions only.

    The special modes (deck, meeting notes, research, helpdesk, Knowledge
    Base, PDF / image summary) neither ask nor use earlier chats.
    """
    hint = (instruction.hint or "").strip()
    return not (
        getattr(instruction, "ppt_options", None)
        or instruction.mode == "research"
        or instruction.detailed is True
        or hint.lower() == "image summary"
        or "CONTROL_KEY-mom" in hint
        or is_pdf_summary_hint(hint)
        or wants_knowledge_base(hint)
        or _instruction_is_helpdesk_rag(instruction)
        or _wants_ppt_generation(
            instruction.message.text or "", mode_hint=instruction.mode or "", action_hint=hint, store=store)
    )


def _run_agent_thread(
    instruction: ChatInstruction,
    q,
    req_id: str = "-",
    inflight_login_id: str = "",
    profile_access: bool = False,
):
    """Execute run_agent (blocking) in a background thread, pushing SSE events into `q`."""
    # Organisation policy: every event of this turn (streamed tokens, final answer, thinking,
    # artifacts) passes through the code filter before it reaches Redis / the browser.
    if code_policy.is_enabled():
        q = code_policy.CodeBlockingQueue(q)
    # Propagate request_id into this thread's contextvars so log lines include it
    token = request_id_var.set(req_id)
    # Every LLM call of this turn carries X-Apex-Turn-Id / X-Apex-Trace-Id (the
    # call site is added per call, in llm_client). Nothing about WHO the user is.
    _turn_token = set_apex_turn(req_id)

    # SSE keepalive: Next.js fetch (undici) may terminate the stream if no bytes arrive for ~60s.
    stop_sse_heartbeat = threading.Event()

    def _sse_heartbeat_loop():
        while not stop_sse_heartbeat.wait(12.0):
            try:
                q.put(("keepalive", {}))
            except Exception:
                break

    _hb_thread = threading.Thread(
        target=_sse_heartbeat_loop,
        daemon=True,
        name="apex-sse-heartbeat",
    )
    try:
        _hb_thread.start()
        fid = instruction.session_id
        tid = (instruction.thread_id or "").strip() or fid
        logger.info(
            "[APEX chat] thread start login_id=%s session_id=%s thread_id=%s mode=%s detailed=%s tool_id=%s",
            instruction.login_id,
            fid,
            tid,
            getattr(instruction, "mode", None),
            getattr(instruction, "detailed", None),
            getattr(instruction, "tool_id", None),
            # NOTE: never log raw message text — may contain PII
        )
        # FileStore + tool cache: upload/session bucket (``fid``). History + save_chat_result: per-chat ``tid``.
        if tid == fid:
            session = session_manager.get_or_create(instruction.login_id, fid)
            store = session.store
            history = list(session.conversation_history)
            active_chat_session = session
        else:
            file_session = session_manager.get_or_create(instruction.login_id, fid)
            thread_session = session_manager.get_or_create(instruction.login_id, tid)
            store = file_session.store
            history = list(thread_session.conversation_history)
            active_chat_session = thread_session

        # Bind thread-scoped PPT session to the store so pipeline tools and state access it seamlessly
        store._apex_ppt_session = getattr(active_chat_session, "ppt_session", None)
        # FIX 2c: Tool cache must stay keyed by upload session so invalidate_tool_cache(upload) still clears it.
        _tool_cache = session_manager.get_tool_cache(instruction.login_id, fid)

        callbacks = AgentCallbacks(
            on_thinking=lambda text: q.put(("thinking", {"step": text})),
            on_tool_start=lambda name, args: q.put(("tool_start", {"tool": name, "args": args})),
            on_tool_result=lambda name, result: q.put(("tool_result", {"result": result})),
            on_reflection=lambda text: q.put(("thinking", {"step": f"Reflection: {text}"})),
            on_verification=lambda score, unverified: q.put(("confidence", {"score": score, "unverified": unverified})),
            on_followup=lambda questions: q.put(("followup", {"questions": questions})),
        )

        def stream_cb(delta: str):
            q.put(("token", {"content": delta}))

        # ── Earlier conversations need the user's consent (episodic_memory/past_context.py) ──
        # This message may answer an open offer to use earlier conversations:
        # yes / no -> answer the ORIGINAL question with / without them (same
        # request settings as then); unsure -> ask once more; anything else ->
        # the offer is dropped and this message is handled as usual.
        _temporary_chat = bool(instruction.temporary_chat or redis_store.is_temporary_chat_mode())
        # PAST_CONTEXT_CONVERSATION_CONSENT_ENABLED: one consent per
        # conversation (memory/search/conversation_consent.py) instead of one
        # per offer. _consent is None when earlier chats may not be used.
        _one_consent = _conversation_consent_enabled()
        _consent = _pending_chats = None
        _plain_chat = _one_consent and _earlier_chats_allowed(instruction, store)
        if _one_consent:
            _past = None
            if _plain_chat:
                _consent = _conversation_consent_services(
                    instruction.login_id, tid, profile_access, _temporary_chat)
            if _consent is not None:
                _past = conversation_consent.handle_reply(
                    _consent, instruction.login_id, tid, instruction.message.text or "",
                    instruction.message.message_id or "")
        else:
            _past = _past_context_reply_sync(
                login_id=instruction.login_id,
                conversation_id=tid,
                message=instruction.message.text or "",
                profile_access=profile_access,
                temporary_chat=_temporary_chat,
            )
        if _past is not None and _past.ask:
            _ask_about_past_context(_past.ask, _past.reply_text, instruction, tid, q)
            return
        if _past is not None and _past.query:
            instruction.message.text = _past.query
            for _attr, _value in _past.restore.items():
                setattr(instruction, _attr, _value)
            # The model gets the original question as this turn's message, not
            # the consent exchange (the stored chat history keeps it).
            history = _drop_offer_exchange(
                history, (_past.offer_question, past_context.UNSURE_QUESTION)
            )
        elif _consent is not None:
            # Searches while the profile loads below.
            _pending_chats = conversation_consent.start_turn(
                _consent, instruction.login_id, tid, instruction.message.text or "", history)

        user_query = instruction.message.text

        # ── Organisation policy: no code generation ───────────────────────────
        # Requests to write / fix / convert code or scripts are refused here, before any LLM call
        # and before routing, so no branch (agent, research, vision, PPT, MoM) can produce code.
        if code_policy.is_enabled() and code_policy.is_code_generation_request(
            instruction.message.text, instruction.hint
        ):
            logger.info("[APEX chat] code-generation request refused by policy (hint=%s)", instruction.hint)
            _emit_agent_result(_code_policy_refusal_result(), q)
            session_manager.append_history(instruction.login_id, tid, "user", user_query or "")
            session_manager.append_history(instruction.login_id, tid, "assistant", code_policy.REFUSAL_MESSAGE)
            try:
                redis_store.save_chat_result(tid, instruction.message.message_id, _code_policy_refusal_result())
            except Exception:
                pass
            return

        intent_system = intent_instruction_from_hint(instruction.hint)
        if code_policy.is_enabled():
            # Second layer for requests the gate does not recognise: every LLM call of this turn
            # that takes system instructions (direct chat, agent, research, vision) gets the rule.
            intent_system = (
                f"{code_policy.POLICY_SYSTEM_RULE}\n\n{intent_system}" if intent_system
                else code_policy.POLICY_SYSTEM_RULE
            )

        # ── Episodic Memory: Build memory context before LLM call ──────────────
        # Follows design.md data flow: retrieve → inject → respond → ingest
        # ADR-04: Graceful degradation - memory failures must not block chat
        # build_memory_context() returns the user profile (persona facts,
        # always included when present) and the summary of THIS conversation.
        # Summaries of earlier conversations are never part of it: they are
        # added below only when the user agreed (past_context.py).
        # Skip memory retrieval in temporary chat mode to prevent access to historical data
        if not _temporary_chat:
            _memory_retrieval_start = time.time()
            _memory_system_prompt = _build_memory_context_sync(
                login_id=instruction.login_id,
                query_text=user_query,
                exclude_conversation_id=tid,
                include_profile=profile_access,
            )
            _memory_retrieval_ms = int((time.time() - _memory_retrieval_start) * 1000)
        else:
            _memory_system_prompt = None
            _memory_retrieval_ms = 0

        if _memory_system_prompt:
            logger.info(
                "[APEX chat] injected memory context (%d chars) in %dms for login=%s thread=%s",
                len(_memory_system_prompt),
                _memory_retrieval_ms,
                instruction.login_id,
                tid,
            )
            # DEBUG: Log the actual memory content to verify it's being retrieved
            logger.debug(
                "[APEX chat] memory content preview: %s...",
                _memory_system_prompt[:200] if len(_memory_system_prompt) > 200 else _memory_system_prompt
            )
            # Merge into intent_system (a genuine system-role channel — see
            # run_direct_chat/run_agent in universal_agent.py, both fold
            # intent_system into the LLM's system message, never the user
            # turn). Memory must stay invisible background instruction, but
            # facts MUST be applied when drafting emails/docs (e.g. address
            # leave mail to manager_name). Do not narrate that you "remember"
            # the user unless they ask what you know about them.
            memory_block = (
                "## LONG-TERM MEMORY CONTEXT (background only)\n"
                "The following is retrieved context about this user from prior "
                "conversations.\n"
                "APPLY these facts when relevant — especially when writing "
                "emails, leave applications, letters, or messages (use exact "
                "names such as manager_name / full_name; never invent "
                "placeholders like [Manager Name] if a real value is listed).\n"
                "Do NOT quote this block, mention that you were given it, or "
                "comment on the user's identity/role unless they explicitly "
                "ask what you know about them.\n"
                f"{_memory_system_prompt}"
            )
            intent_system = f"{intent_system}\n\n{memory_block}" if intent_system else memory_block
        else:
            logger.debug(
                "[APEX chat] no relevant memory context for login=%s thread=%s (took %dms)",
                instruction.login_id,
                tid,
                _memory_retrieval_ms,
            )

        # ── Earlier conversations: ask before using them ───────────────────────
        # Not a reply to an offer: if an earlier conversation would genuinely
        # help with this message (keyword prefilter + model judge), end the
        # turn with a question to the user instead of answering. Summaries the
        # user already agreed to in this conversation come back without asking.
        if _one_consent:
            if _pending_chats is not None:
                _past = conversation_consent.finish_turn(
                    _consent, _pending_chats, instruction.login_id, tid,
                    memory_context=_memory_system_prompt or "",
                    may_ask=_past_context_offer_allowed(instruction),
                    message_id=instruction.message.message_id or "",
                    settings={
                        "hint": instruction.hint,
                        "mode": instruction.mode,
                        "detailed": instruction.detailed,
                    },
                    on_thinking=lambda text: q.put(("thinking", {"step": text})),
                )
                if _past.ask:
                    _ask_about_past_context(_past.ask, user_query or "", instruction, tid, q)
                    return
            _extra = [conversation_consent.PEOPLE_RULE, conversation_consent.PAST_RULE] if _plain_chat else []
            _extra.append(getattr(_past, "note", ""))
            if _past is not None and _past.summaries:
                _extra += [conversation_consent.DETAIL_RULE, _past.details]
            intent_system = "\n\n".join(part for part in (intent_system, *_extra) if part)
        elif _past is None and _past_context_offer_allowed(instruction):
            _past = _past_context_offer_sync(
                login_id=instruction.login_id,
                conversation_id=tid,
                query=user_query or "",
                profile_access=profile_access,
                temporary_chat=_temporary_chat,
                memory_context=_memory_system_prompt or "",
                settings={
                    "hint": instruction.hint,
                    "mode": instruction.mode,
                    "detailed": instruction.detailed,
                },
                on_thinking=lambda text: q.put(("thinking", {"step": text})),
            )
            if _past is not None and _past.ask:
                _ask_about_past_context(_past.ask, user_query or "", instruction, tid, q)
                return

        _past_block = past_context.format_past_summaries(_past.summaries) if _past is not None else ""
        if _past_block:
            logger.info(
                "[APEX chat] injected %d agreed earlier-conversation summaries (%d chars) login=%s thread=%s",
                len(_past.summaries), len(_past_block), instruction.login_id, tid,
            )
            _past_block = f"## EARLIER CONVERSATIONS (the user agreed to use them)\n{_past_block}"
            intent_system = f"{intent_system}\n\n{_past_block}" if intent_system else _past_block

        # Past-conversation search (search_past_conversations): offered to the
        # model for this turn only, for a verified user, outside temporary chat,
        # and only when the user agreed to use their earlier conversations.
        _past_search_token = _bind_past_conversation_search(
            login_id=instruction.login_id,
            conversation_id=tid,
            profile_access=profile_access,
            temporary_chat=_temporary_chat,
            consented=bool(_past is not None and _past.allow_search),
            agreed_words=_past.search_words if _past is not None else None,
        )

        # Log feature access for Helpdesk QA
        if _instruction_is_helpdesk_rag(instruction):
            log_feature_access(user_id=instruction.login_id, feature_name="HELPDESK")

        # The frontend now routes all queries to the Apex backend, which uses run_agent()
        # for all types of queries including helpdesk. The tool_id and department_qa
        # parameters are still passed through and can be used by the agent for context.
        if _instruction_is_helpdesk_rag(instruction):
            logger.info(
                "[APEX chat] helpdesk_qa detected - using Apex agent with department filters",
            )
            q.put(("thinking", {"step": "Processing helpdesk query using Apex knowledge base…"}))

            # Start timing for helpdesk query
            helpdesk_start_time = time.time()

        # Enrich query only with files referenced on *this* request (not stale session store).
        attached_files = []
        ctx = instruction.context
        if isinstance(ctx, list):
            attached_files.extend(x for x in ctx if isinstance(x, str) and x.strip())
        if instruction.message.content_key and instruction.message.content_key.filename:
            fname = instruction.message.content_key.filename
            if fname not in attached_files:
                attached_files.append(fname)

        # Follow-up turns often omit `files` in the JSON body; image bytes stay in the session
        # FileStore. Re-bind *all* session images whenever the request did not list new files,
        # so we keep using the vision LLM for the whole thread. Multimodal models can answer
        # normal follow-up text as well as "look at the image again" without switching away
        # to text-only routing (which previously broke re-analyze and was confusing).
        if not attached_files:
            session_imgs = _image_filenames_in_session_store(store)
            if session_imgs:
                attached_files = list(session_imgs)
                logger.info(
                    "[APEX chat] reusing %s image(s) from session store (no files in request): %s",
                    len(attached_files),
                    attached_files[:5],
                )

        if attached_files:
            file_list = ", ".join(attached_files)
            user_query = f"{user_query}\n\n[User has attached/uploaded these files: {file_list}]"
            # FIX 4 (defensive): If files were listed but the store is empty, the file was
            # likely uploaded to a different session bucket. Warn the user rather than silently
            # routing to direct chat (which would give a generic answer instead of file analysis).
            if store.file_count() == 0:
                logger.warning(
                    "[APEX chat] attached_files=%s but store is empty for session=%s login=%s — possible session mismatch",
                    attached_files, fid, instruction.login_id,
                )
                q.put(("thinking", {"step": (
                    "⚠️ Your uploaded file could not be found in this session. "
                    "Please re-upload your file and try again."
                )}))
        else:
            user_query = _strip_spurious_attachment_markers(user_query or "")

        # PDF tools (e.g. ``pdf_summarize_document``) should prefer this list over
        # all keys in ``store.pdf_indexes`` — the session can retain 6+ PDFs when
        # the UI only sent 3 ids (re-uploads with uniquified names, earlier turns, etc.)
        store.request_scoped_file_names = list(attached_files) if attached_files else None

        # MCP connectors this user added: their tools are available to the agent for this turn only.
        # If the user switched MCP off, chat runs with no MCP tools at all (built-in NSE ones included).
        try:
            from app.features.mcp.registry import get_mcp_enabled, tool_defs_for_user

            store.mcp_disabled = not get_mcp_enabled(instruction.login_id)
            store.remote_mcp_tools = {} if store.mcp_disabled else tool_defs_for_user(instruction.login_id)
        except Exception as _mcp_exc:
            logger.warning("[APEX chat] could not load MCP connectors: %s", _mcp_exc)
            store.mcp_disabled = False
            store.remote_mcp_tools = {}

        # ── PDF Summarizer (external service) ─────────────────────────────────
        # PDFs attached to *this* message (their original bytes are in the session store).
        pdf_summary_files = attached_pdf_names(attached_files, store.raw_bytes)
        # Follow-up questions: give the agent the summaries + verified facts produced earlier
        # for PDFs still in this session (the service itself deletes them after 10 minutes).
        _stored_pdf_summaries = getattr(store, "pdf_summaries", None) or {}
        if _stored_pdf_summaries:
            _pdf_ctx = build_followup_context(_stored_pdf_summaries, store.pdf_indexes.keys())
            if _pdf_ctx:
                intent_system = f"{intent_system}\n\n{_pdf_ctx}" if intent_system else _pdf_ctx

        research_query = user_query
        if intent_system:
            research_query = (
                f"[User-selected UI mode — follow in the full report]\n{intent_system}\n\n---\n\n"
                f"{user_query}"
            )

        # Decide: PPT pipeline / research / standard chat
        use_ppt = _wants_ppt_generation(
            instruction.message.text or "",
            mode_hint=getattr(instruction, "mode", None) or "",
            action_hint=(instruction.hint or ""),
            store=store,
        )
        use_mom = _wants_mom_generation(instruction, store)

        # Knowledge Base: only while its feature-list item is selected and the flag is on.
        use_knowledge_base = wants_knowledge_base(instruction.hint)

        # PDF Summarizer service: "PDF Summary" bubble, or an explicit "summarize this PDF" typed
        # in chat — only when a PDF is attached to this message. PPT / MoM requests win.
        use_pdf_summary = not use_ppt and not use_mom and wants_pdf_summary(
            instruction.message.text or "",
            instruction.hint,
            pdf_summary_files,
        )

        # Research orchestrator only when the user explicitly opts in (checkbox / Detailed)
        # or chooses the "deep research" mode — never infer from query text alone.
        use_research = not use_ppt and not use_mom and not use_pdf_summary and (
            instruction.mode == "research" or instruction.detailed is True
        )
        logger.info(
            "[APEX chat] routing use_ppt=%s use_mom=%s use_pdf_summary=%s use_research=%s (mode=%s detailed=%s)",
            use_ppt,
            use_mom,
            use_pdf_summary,
            use_research,
            instruction.mode,
            instruction.detailed,
        )

        is_image_summary_mode = (instruction.hint or "").strip().lower() == "image summary"
        image_inputs = _collect_attached_images(store, attached_files)

        # Log feature access for OCR (Image Summary)
        if is_image_summary_mode:
            log_feature_access(user_id=instruction.login_id, feature_name="OCR")

        # Any chat turn with image attachments should use the vision model, not plain text LLM.
        if image_inputs:
            logger.info(
                "[APEX chat] vision (summarize_images) images=%s hint_image_summary=%s session_id=%s",
                len(image_inputs),
                is_image_summary_mode,
                fid,
            )

            # Start timing for image summary
            start_time = time.time()

            answer = summarize_images(
                user_prompt=instruction.message.text or "",
                images=image_inputs,
                intent_system=intent_system,
                # Multi-turn memory for the vision model. Without this, follow-ups
                # like "to a kid" / "what's different" had no context and the
                # model fell back to a canned OCR dump.
                conversation_history=history,
                # Only ask the vision model for a structured summary when the
                # user actually chose the "Image Summary" intent bubble, OR
                # they dropped an image with no question at all. For every
                # other case the user's own question drives the answer.
                force_structured_summary=(
                    is_image_summary_mode
                    or not (instruction.message.text or "").strip()
                ),
            )

            # Calculate processing time and log image summary
            processing_time_ms = (time.time() - start_time) * 1000
            success = not str(answer).startswith("[ERROR]")

            log_image_summary(
                user_id=instruction.login_id,
                image_count=len(image_inputs),
                processing_time_ms=processing_time_ms,
                success=success,
                error=str(answer) if not success and str(answer).startswith("[ERROR]") else None,
            )
            result = {
                "answer": answer,
                "tool_calls": [],
                "confidence": 1.0 if not str(answer).startswith("[ERROR]") else 0.0,
                "unverified": [],
                "followup_questions": [],
                "excel_bytes": None,
                "excel_filename": None,
                "pdf_bytes": None,
                "thinking_steps": [],
                "reflections": [],
            }
            result = _scrub_code_from_result(result)
            answer = result["answer"]
            _emit_agent_result(result, q)
            # Update in-memory conversation history + sync to Redis
            logger.info(
                "[APEX chat] completed answer_len=%s keys=%s",
                len(answer or ""),
                list(result.keys()),
            )
            if is_blocked(answer):
                # The refused message is not saved to history (it would be sent
                # to the model, and to memory extraction, on every later turn).
                session_manager.append_history(instruction.login_id, tid, "user", WITHHELD_HISTORY_TEXT)
                session_manager.append_history(instruction.login_id, tid, "assistant", friendly_block_message(answer))
            else:
                session_manager.append_history(instruction.login_id, tid, "user", user_query)
                session_manager.append_history(instruction.login_id, tid, "assistant", answer)
            try:
                msg_id = instruction.message.message_id
                redis_store.save_chat_result(tid, msg_id, result)
            except Exception:
                pass
            return

        if use_knowledge_base:
            from app.features.knowledge_base.service import run_chat_turn

            logger.info("[APEX chat] routing use_knowledge_base=True")
            result = run_chat_turn(
                instruction.message.text or "",
                history=history,
                on_token=stream_cb,
                on_phase=lambda msg: q.put(("thinking", {"step": msg})),
            )
            _emit_agent_result(result, q)

        elif use_pdf_summary:
            # One file per message in the UI: summarize the PDF attached to this message.
            pdf_name = pdf_summary_files[0]
            _pdf_idx = store.pdf_indexes.get(pdf_name)
            _pdf_pages = getattr(_pdf_idx, "total_pages", 0) or 0
            logger.info("[APEX chat] pdf summary via service file=%r pages=%s", pdf_name, _pdf_pages)

            def _pdf_phase(message: str) -> None:
                q.put(("research_phase", {"phase": "PDF Summary", "message": message}))

            _slow_note = " Large documents can take up to ~10 minutes." if _pdf_pages > 50 else ""
            _pdf_phase(f"Sending {pdf_name} to the PDF summarizer…{_slow_note}")

            pdf_record = None
            try:
                pdf_record = summarize_pdf_via_service(
                    store,
                    pdf_name,
                    on_stage=lambda _stage, label: _pdf_phase(f"{label}…{_slow_note}"),
                )
                answer = _shield_block(pdf_record["markdown"])
            except SummarizerUnavailable as exc:
                logger.warning("[APEX chat] pdf summarizer unavailable file=%r", pdf_name)
                answer = str(exc)
            except SummarizerError as exc:
                logger.info("[APEX chat] pdf summary not produced file=%r reason=%s", pdf_name, exc)
                answer = str(exc)

            # Not streamed: the finished summary is sent in one authoritative answer event.
            q.put(("answer", {"content": answer}))
            if pdf_record:
                q.put(("confidence", {"score": 1.0, "unverified": []}))

            result = {
                "answer": answer,
                "tool_calls": [{"tool": "pdf_summarize_document", "args": {"file": pdf_name}}],
                "confidence": 1.0 if pdf_record else 0.0,
                "unverified": [],
                "followup_questions": [],
                "excel_bytes": None,
                "excel_filename": None,
                "pdf_bytes": None,
                "thinking_steps": [],
                "reflections": [],
                # Kept on the Apex side (the service deletes results 10 minutes after a job ends).
                "pdf_summary": (
                    {
                        "file_name": pdf_name,
                        "title": pdf_record.get("title"),
                        "job_id": pdf_record.get("job_id"),
                        "status": pdf_record.get("status"),
                        "page_count": pdf_record.get("page_count"),
                        "doc_type": pdf_record.get("doc_type"),
                        "verified_facts": pdf_record.get("facts") or [],
                    }
                    if pdf_record
                    else None
                ),
            }

        elif use_mom:
            try:
                from app.features.meeting_notes.orchestrator import run_mom_generation, MomCallbacks
                
                mom_cb = MomCallbacks(
                    on_phase=lambda phase, msg: q.put(
                        ("research_phase", {"phase": phase, "message": msg})
                    ),
                )
                result = run_mom_generation(
                    user_query=user_query,
                    store=store,
                    callbacks=mom_cb,
                )
                answer = _shield_block(result.get("report", "No Meeting Notes generated."))
                q.put(("answer", {"content": answer}))
                
                if result.get("mom_bytes"):
                    fname = result.get("mom_filename", "meeting_notes.md")
                    did = artifact_store.save(result["mom_bytes"], fname)
                    q.put(
                        (
                            "artifact",
                            {
                                "type": "html", # html files download nicely and can be opened in browser
                                "filename": fname,
                                "download_id": did,
                            },
                        )
                    )
                q.put(("confidence", {"score": result.get("confidence", 1.0), "unverified": result.get("unverified", [])}))
                followups = result.get("followup_questions", [])
                if followups:
                    q.put(("followup", {"questions": followups}))
            except Exception as mom_exc:
                logger.exception("[APEX chat] mom generation failed: %s", mom_exc)
                q.put(("thinking", {"step": "Meeting Notes generation failed — falling back to standard text answer…"}))
                q.put((
                    "answer",
                    {"content": (
                        "> ⚠️ **Meeting Notes generation encountered an error.** "
                        "Providing a standard text-based answer instead.\n\n"
                    )},
                ))
                result = run_agent(
                    user_query=user_query,
                    store=store,
                    conversation_history=history,
                    stream_callback=stream_cb,
                    callbacks=callbacks,
                    intent_system=intent_system,
                    tool_result_cache=_tool_cache,
                )
                _emit_agent_result(result, q)
                
        elif use_ppt:
            try:
                from app.features.ppt.apex_ppt.pipeline import PipelineCallbacks, run_pipeline
                from app.features.ppt.apex_ppt.state import get_or_create_session

                ppt_cb = PipelineCallbacks(
                    on_phase=lambda phase, msg: q.put(
                        ("research_phase", {"phase": phase, "message": msg})
                    ),
                )
                result = run_pipeline(
                    user_query=user_query,
                    store=store,
                    conversation_history=history,
                    callbacks=ppt_cb,
                    options=instruction.ppt_options,
                )
                active_chat_session.ppt_session = getattr(store, "_apex_ppt_session", None)
                answer = _shield_block(result.get("report", "No presentation generated."))
                q.put(("answer", {"content": answer}))

                if result.get("ppt_bytes"):
                    fname = result.get("ppt_filename", "presentation.pptx")
                    did = artifact_store.save(result["ppt_bytes"], fname)
                    q.put(
                        (
                            "artifact",
                            {
                                "type": "ppt",
                                "filename": fname,
                                "download_id": did,
                            },
                        )
                    )

                q.put(
                    (
                        "confidence",
                        {
                            "score": result.get("confidence", 1.0),
                            "unverified": result.get("unverified", []),
                        },
                    )
                )
                followups = result.get("followup_questions", [])
                if followups:
                    q.put(("followup", {"questions": followups}))
            except Exception as ppt_exc:
                logger.exception("[APEX chat] ppt generation failed: %s", ppt_exc)
                _pdf_attached = any(str(name).lower().endswith(".pdf") for name in (attached_files or []))
                # FIX 3.4 — Tell the user that presentation generation failed before
                # falling back to a standard text answer, so they are not left wondering
                # why no download button appears.
                if _pdf_attached:
                    # The user's PDF is the source: never fall back to a source-free answer.
                    _pdf_msg = (
                        "Presentation generation from the PDF failed. Please retry, or remove the PDF to "
                        "continue without it. No presentation was generated without your source."
                    )
                    q.put(("answer", {"content": _pdf_msg}))
                    result = {"report": _pdf_msg, "ppt_bytes": b"", "followup_questions": [],
                              "confidence": 0.0, "unverified": []}
                else:
                    q.put(("thinking", {"step": "Presentation generation failed — falling back to text answer\u2026"}))
                    q.put((
                        "answer",
                        {"content": (
                            "> ⚠️ **Presentation generation encountered an error.** "
                            "Providing a text-based answer instead. "
                            "You can ask me to try again, or download the content as a PDF report.\n\n"
                        )},
                    ))
                    result = run_agent(
                        user_query=user_query,
                        store=store,
                        conversation_history=history,
                        stream_callback=stream_cb,
                        callbacks=callbacks,
                        intent_system=intent_system,
                        tool_result_cache=_tool_cache,
                    )
                    _emit_agent_result(result, q)
        elif use_research:
            try:
                from app.features.research.orchestrator import run_research, ResearchCallbacks

                research_cb = ResearchCallbacks(
                    on_phase_start=lambda phase, msg: q.put(("research_phase", {"phase": phase, "message": msg})),
                    on_tool_start=lambda name, args: q.put(("tool_start", {"tool": name, "args": args})),
                    on_tool_result=lambda name, result: q.put(("tool_result", {"result": str(result)[:500]})),
                    on_synthesis=lambda text: q.put(("thinking", {"step": f"Synthesizing: {text}"})),
                    on_verification=lambda score, claims: q.put(("confidence", {"score": score, "unverified": claims})),
                    on_diagram=lambda diagram: q.put(("thinking", {"step": "Generated diagram"})),
                )

                research_store = _research_file_store(store, instruction)
                result = run_research(
                    user_query=research_query,
                    store=research_store,
                    callbacks=research_cb,
                )

                answer = _shield_block(result.get("report", "No report generated."))
                q.put(("answer", {"content": answer}))

                # Artifacts
                if result.get("excel_bytes"):
                    fname = result.get("excel_filename", "research_output.xlsx")
                    did = artifact_store.save(result["excel_bytes"], fname)
                    q.put(("artifact", {"type": "excel", "filename": fname, "download_id": did}))
                if result.get("pdf_bytes"):
                    did = artifact_store.save(result["pdf_bytes"], "research_report.pdf")
                    q.put(("artifact", {"type": "pdf", "filename": "research_report.pdf", "download_id": did}))

                # Confidence
                q.put(("confidence", {
                    "score": result.get("confidence", 1.0),
                    "unverified": result.get("unverified", []),
                }))

                # Follow-up suggestions (same SSE as standard agent path)
                followups = result.get("followup_questions", [])
                if followups:
                    q.put(("followup", {"questions": followups}))

            except ImportError:
                # Fallback to standard agent if research_orchestrator not available
                result = run_agent(
                    user_query=user_query,
                    store=store,
                    conversation_history=history,
                    stream_callback=stream_cb,
                    callbacks=callbacks,
                    intent_system=intent_system,
                    tool_result_cache=_tool_cache,
                )
                _emit_agent_result(result, q)
        else:
            # Deterministic path: LLMs often hallucinate "Item1/Item2" here — run the tool ourselves.
            original_text = instruction.message.text or ""
            pref_raw = None
            if (
                store.excel_files
                and store.pdf_indexes
                and _wants_excel_terms_in_pdf(original_text)
            ):
                pref_raw = _run_excel_pdf_prefetch(store)
            if pref_raw is not None:
                logger.info("[APEX chat] excel_pdf_find_terms prefetch (deterministic, skip ReAct)")
                q.put(("thinking", {"step": "Searching each Excel value in the PDF…"}))
                q.put(("tool_start", {"tool": "excel_pdf_find_terms", "args": {}}))
                q.put(("tool_result", {"result": pref_raw[:8000]}))
                result = {
                    "answer": _format_excel_pdf_prefetch_answer(pref_raw),
                    "tool_calls": [{"tool": "excel_pdf_find_terms", "args": {}}],
                    "confidence": 1.0,
                    "confidence_label": "High",
                    "unverified": [],
                    "followup_questions": [],
                    "excel_bytes": None,
                    "excel_filename": None,
                    "pdf_bytes": None,
                    "thinking_steps": ["excel_pdf_find_terms (server-side, grounded)"],
                    "reflections": [],
                }
                _emit_agent_result(result, q)
            if pref_raw is None:
                logger.info("[APEX chat] calling run_agent (standard)")
                result = run_agent(
                    user_query=user_query,
                    store=store,
                    conversation_history=history,
                    stream_callback=stream_cb,
                    callbacks=callbacks,
                    intent_system=intent_system,
                    tool_result_cache=_tool_cache,
                )
                _emit_agent_result(result, q)

        # Update in-memory conversation history + sync to Redis
        result = _scrub_code_from_result(result)
        answer = result.get("answer") or result.get("report", "")
        # A refused turn (agent result flagged, or a refusal marker anywhere in a
        # report) is not saved: the blocked message would be replayed to the model
        # in every later turn's history and extracted into long-term memory.
        turn_blocked = bool(result.get("guardrail_blocked")) or contains_block(answer)
        logger.info(
            "[APEX chat] completed answer_len=%s keys=%s",
            len(answer or ""),
            list(result.keys()) if isinstance(result, dict) else type(result),
        )

        # Log NSE_GPT feature access for standard chat (when not OCR or Helpdesk)
        # This is logged at the end of the thread to ensure we don't double-count
        # If we reach here, it means it's not OCR or Helpdesk
        if not is_image_summary_mode and not _instruction_is_helpdesk_rag(instruction):
            log_feature_access(user_id=instruction.login_id, feature_name="NSE_GPT")

        # Log helpdesk chatbot interaction if applicable
        if _instruction_is_helpdesk_rag(instruction) and hasattr(locals(), 'helpdesk_start_time'):
            processing_time_ms = (time.time() - helpdesk_start_time) * 1000
            departments = getattr(instruction, "department_qa", []) or []

            log_helpdesk_chatbot(
                user_id=instruction.login_id,
                query=user_query,
                response_length=len(answer),
                processing_time_ms=processing_time_ms,
                departments=departments,
            )

        # FIX: For long messages, save a compressed digest to session history rather
        # than the full raw text.  This prevents future turns from inheriting a history
        # that blows Groq's 72k-char budget, while still preserving enough context
        # for the model to understand what the user was asking about.
        _HISTORY_MAX_CHARS = int(os.environ.get("APEX_HISTORY_MAX_MESSAGE_CHARS", "4000"))
        if len(user_query) > _HISTORY_MAX_CHARS:
            _head = user_query[:2000]
            _tail = user_query[-500:] if len(user_query) > 2500 else ""
            _sep  = "\n\n[… middle section omitted in history …]\n\n" if _tail else ""
            history_query = (
                f"[Long message: {len(user_query):,} chars originally. First 2000 chars:]\n"
                f"{_head}{_sep}{_tail}"
            )
        else:
            history_query = user_query

        # PDF summaries can run to thousands of words. History keeps a shortened copy; the full
        # summary + verified facts stay on the FileStore (follow-up context) and in the Redis result.
        history_answer = answer
        if use_pdf_summary and len(answer or "") > _HISTORY_MAX_CHARS:
            history_answer = (
                f"{answer[:_HISTORY_MAX_CHARS]}\n\n"
                "[… rest of the PDF summary omitted in history; full summary is in the PDF context …]"
            )

        if turn_blocked:
            session_manager.append_history(instruction.login_id, tid, "user", WITHHELD_HISTORY_TEXT)
            session_manager.append_history(instruction.login_id, tid, "assistant", friendly_block_message(answer))
        else:
            # A reply to an offer about earlier conversations: the chat history
            # keeps what the user typed ("yes"); memory ingestion below keeps
            # the original question it answered (history_query).
            _history_user_text = (
                _past.reply_text if _past is not None and _past.query else history_query
            )
            session_manager.append_history(instruction.login_id, tid, "user", _history_user_text)
            session_manager.append_history(instruction.login_id, tid, "assistant", history_answer)

        # Persist the full chat result (tool calls, confidence, etc.) to Redis
        try:
            msg_id = instruction.message.message_id
            redis_store.save_chat_result(tid, msg_id, result)
        except Exception:
            pass  # Redis unavailable — results still streamed to client

        # ── Episodic Memory: Ingest turn after response ──────────────────────
        # Follows design.md data flow: retrieve → inject → respond → ingest
        # ADR-04: Ingestion is fire-and-forget - failures must not affect chat UX
        #
        # For standard chat turns (no files or files properly analyzed), always ingest
        # the conversation into episodic memory. This ensures the conversation history
        # is preserved for future retrieval and context.
        _tool_calls = (result.get("tool_calls") or []) if isinstance(result, dict) else []
        _content_analyzed = any(
            (TOOLS.get(tc.get("tool")).category in _CONTENT_ANALYSIS_TOOL_CATEGORIES)
            for tc in _tool_calls
            if isinstance(tc, dict) and TOOLS.get(tc.get("tool"))
        )
        _has_unanalyzed_attachments = bool(attached_files) and not _content_analyzed

        # DIAGNOSTIC LOGGING: Detailed analysis of why summarization might be skipped
        logger.info(
            "=== CHAT EPISODIC MEMORY INGESTION ANALYSIS ===",
            extra={
                "login_id": instruction.login_id,
                "conversation_id": tid,
                "attached_files": attached_files,
                "tool_calls": [tc.get("tool") for tc in _tool_calls if isinstance(tc, dict)],
                "content_analysis_tool_categories": _CONTENT_ANALYSIS_TOOL_CATEGORIES,
                "content_analyzed": _content_analyzed,
                "has_unanalyzed_attachments": _has_unanalyzed_attachments
            }
        )

        _turn_confidence = result.get("confidence") if isinstance(result, dict) else None

        if turn_blocked:
            logger.info("[APEX chat] blocked turn: skipping episodic-memory ingestion")
        # Skip episodic memory ingestion if temporary chat mode is enabled
        if not turn_blocked and not (instruction.temporary_chat or redis_store.is_temporary_chat_mode()):
            try:
                logger.info(
                    "=== CHAT CALLING _INGEST_TURN_SYNC ===",
                    extra={
                        "login_id": instruction.login_id,
                        "conversation_id": tid,
                        "human_message_length": len(history_query if 'history_query' in locals() else user_query),
                        "ai_message_length": len(answer),
                        "has_unanalyzed_attachments": _has_unanalyzed_attachments,
                        "confidence": _turn_confidence
                    }
                )
                _ingest_turn_sync(
                    login_id=instruction.login_id,
                    conversation_id=tid,
                    human_message=history_query if 'history_query' in locals() else user_query,
                    ai_message=answer,
                    model_name=getattr(instruction, "tool_id", None) or None,
                    has_unanalyzed_attachments=_has_unanalyzed_attachments,
                    confidence=_turn_confidence,
                    temporary_chat=instruction.temporary_chat or redis_store.is_temporary_chat_mode(),
                    update_profile=profile_access,
                    history=history,
                )
            except Exception as exc:
                logger.error(
                    "=== CHAT _INGEST_TURN_SYNC FAILED ===",
                    extra={
                        "login_id": instruction.login_id,
                        "conversation_id": tid,
                        "error": str(exc),
                        "exception_type": type(exc).__name__
                    },
                    exc_info=True
                )

    except GuardrailBlockedError as gb:
        # A multi-step pipeline (map-reduce, research, deck, MoM) hit a refusal
        # and stopped. Nothing is saved to history or memory for this turn.
        logger.info("[APEX chat] turn stopped by the guardrail (category=%s)", blocked_category(gb.text))
        q.put(("answer", {"content": friendly_block_message(gb.text)}))
    except Exception as e:
        logger.exception("[APEX chat] thread error: %s", e)
        q.put(("answer", {"content": (
            "Something went wrong while processing your request. "
            "**Please try again** — if the problem persists, try rephrasing your question or "
            "uploading a different file."
        )}))
    finally:
        s = locals().get("store")
        if s is not None and getattr(s, "request_scoped_file_names", None) is not None:
            s.request_scoped_file_names = None
        if s is not None and getattr(s, "remote_mcp_tools", None):
            s.remote_mcp_tools = {}
        if s is not None and getattr(s, "mcp_disabled", False):
            s.mcp_disabled = False
        try:
            _release_inflight_slot(inflight_login_id or instruction.login_id)
        except Exception as rel_exc:
            logger.warning("[APEX chat] inflight slot release failed: %s", rel_exc)
        stop_sse_heartbeat.set()
        if locals().get("_past_search_token") is not None:
            from app.features.memory.search import turn_search
            turn_search.unbind(locals()["_past_search_token"])
        reset_apex_turn(_turn_token)
        request_id_var.reset(token)
        logger.info("[APEX chat] thread done, sending SSE done")
        q.put(None)  # sentinel: stream is done

