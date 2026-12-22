"""MemoryManager: the running summary of each conversation.

Moved out of manager.py unchanged. MemoryManager inherits this class.
"""

import logging
import asyncio
import re
from typing import Any, Dict, List, Optional
from app.features.memory.service.constants import (
    _CONVERSATION_SUMMARY_PROMPT,
    _CONVERSATION_SUMMARY_SHORTEN_PROMPT,
)

# Same logger as manager.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.service.manager")


class ConversationSummaryMixin:
    """Conversation summary methods of MemoryManager."""

    async def _oracle_conversation_summary(
        self, login_id: str, conversation_id: str
    ) -> Optional[Dict[str, Any]]:
        """One conversation summary from Oracle (EM_EPISODIC_SUMMARIES)."""
        try:
            return await self.oracle_dal.get_conversation_summary_state(login_id, conversation_id)
        except Exception:
            # No pooled Oracle connection (e.g. the local SQLite store):
            # look it up among the user's latest summaries.
            rows = await self.oracle_dal.list_conversation_summary_candidates(
                login_id=login_id, limit=200,
            )
            row = next((r for r in rows if r.get("conversation_id") == conversation_id), None)
            if row is None:
                return None
            return {"conversation_id": conversation_id, "summary": row.get("summary") or "",
                    "topic": row.get("topic"), "activity_ms": row.get("timestamp_ms") or 0}

    async def _save_conversation_summary(self, **fields: Any) -> bool:
        """Save a consolidated summary (upsert_conversation_summary fields).

        Hybrid on: Redis first, Oracle follows in the background. A Redis
        failure falls back to the direct Oracle write used when it is off.
        """
        if not self.conversation_summary_hybrid_enabled:
            return await self.oracle_dal.upsert_conversation_summary(**fields)

        from app.features.memory.summaries.conversation_summary_store import (
            COMMITTED,
            STALE,
            UNCHANGED,
            build_record,
        )

        login_id, conversation_id = fields["login_id"], fields["conversation_id"]
        store = self.conversation_summary_store
        record = build_record(
            login_id,
            conversation_id,
            fields["summary_content"],
            fields.get("topic"),
            fields["source_turn_count"],
            fields["consolidated_through_ts_ms"],
            fields["summary_timestamp_ms"],
            fields.get("model_name"),
        )
        try:
            result = await store.commit(login_id, conversation_id, record)
            if result.status in (COMMITTED, UNCHANGED, STALE):
                logger.info(
                    "[CONV_SUMMARY_HYBRID] %s conversation=%s login=%s rev=%s",
                    result.status, conversation_id, login_id, result.revision,
                )
                return True
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Redis write %s for conversation=%s; writing Oracle directly",
                result.status, conversation_id,
            )
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Redis write failed for conversation=%s; "
                "writing Oracle directly: %s", conversation_id, exc,
            )
        saved = await self.oracle_dal.upsert_conversation_summary(**fields)
        if saved:
            try:
                await store.invalidate(login_id, conversation_id)
            except Exception:
                pass  # Redis down: reads use Oracle until it is back
        return saved

    async def _load_conversation_summary(
        self, login_id: str, conversation_id: str
    ) -> Optional[Dict[str, Any]]:
        """The stored summary to update (Redis first when the hybrid store is on).

        Raises when it cannot be read, so a read failure never restarts the
        summary from only the newest turns.
        """
        if self.conversation_summary_hybrid_enabled:
            return await self.conversation_summary_store.get_summary(
                login_id, conversation_id, strict=True
            )
        return await self.oracle_dal.get_conversation_summary_state(login_id, conversation_id)

    async def _merge_conversation_summary(
        self, conversation_id: str, previous: str, transcript_lines: List[str]
    ) -> Optional[str]:
        """Fold new transcript lines into the summary, one chunk per model call.

        Returns the updated summary (at most
        memory_conversation_summary_max_chars), or None when a model call
        gave no usable text; nothing is saved then.
        """
        limit = max(200, int(getattr(self.config, "memory_conversation_summary_max_chars", 2000)))
        chunk_chars = max(500, int(getattr(self.config, "memory_consolidation_chunk_chars", 5000)))
        chunks: List[str] = []
        current: List[str] = []
        size = 0
        for line in transcript_lines:
            line = line[:chunk_chars]
            if current and size + len(line) + 1 > chunk_chars:
                chunks.append("\n".join(current))
                current, size = [], 0
            current.append(line)
            size += len(line) + 1
        if current:
            chunks.append("\n".join(current))

        from app.shared.llm import chat as llm_chat

        summary = previous.strip()
        for number, chunk in enumerate(chunks, 1):
            # Room left under the cap for this chunk's text (some minimum,
            # or a long summary could not grow at all; shortened below), and
            # at most what one reply can hold.
            room = max(400, limit - len(summary) - 1) if summary else limit
            room = min(room, self._SUMMARY_ADDITION_MAX_CHARS)
            # The model sees only the latest part of a long summary: it is
            # context for the new text, which the code appends to the whole
            # summary. The full text would not fit the model's context window
            # (4096 tokens with the local model) next to a chunk of turns.
            context = self._summary_tail(summary, self._SUMMARY_CONTEXT_CHARS)
            messages = [
                {"role": "system", "content": _CONVERSATION_SUMMARY_PROMPT.format(limit=room)},
                {
                    "role": "user",
                    "content": f"Current summary:\n{context or '(none yet)'}\n\nNew messages:\n{chunk}",
                },
            ]
            try:
                raw = await asyncio.to_thread(
                    llm_chat, messages, 0.0, 1024, call_site="memory_consolidate"
                )
            except Exception as exc:
                logger.warning(
                    "Conversation consolidation LLM call failed for %s: %s", conversation_id, exc
                )
                return None
            addition = self._clean_summary_text(raw)
            shown = context.lstrip("\u2026 ")
            if summary and shown and addition.startswith(shown):
                # The model returned the summary it was shown after all.
                addition = addition[len(shown):].strip()
                if not addition:
                    logger.info(
                        "Consolidation chunk %d/%d conversation=%s added nothing new",
                        number, len(chunks), conversation_id,
                    )
                    continue
            if not addition:
                logger.warning(
                    "Consolidation chunk %d/%d conversation=%s: no usable model text",
                    number, len(chunks), conversation_id,
                )
                return None
            # The stored summary is kept word for word; only the cap below
            # can shorten it.
            text = f"{summary} {addition}".strip() if summary else addition
            if len(text) > limit:
                text = await self._shorten_summary(text, limit, llm_chat)
            logger.info(
                "Consolidation chunk %d/%d conversation=%s previous_length=%d summary_length=%d",
                number, len(chunks), conversation_id, len(summary), len(text),
            )
            if not text:
                return None
            summary = self._cap_summary_text(text, limit)
        return summary or None

    # Longest text the model is asked to add for one chunk of turns (one
    # reply of 1024 tokens), and how much of the stored summary it is shown.
    _SUMMARY_ADDITION_MAX_CHARS = 3000
    _SUMMARY_CONTEXT_CHARS = 3000
    # Shortening works on pieces of this size, each in its own model call,
    # so every request and reply fits a 4096-token context window.
    _SUMMARY_SHORTEN_PIECE_CHARS = 5000

    @staticmethod
    def _summary_tail(summary: str, max_chars: int) -> str:
        """The summary, or its last max_chars from a sentence start, marked '\u2026'."""
        if len(summary) <= max_chars:
            return summary
        tail = summary[-max_chars:]
        start = tail.find(". ")
        if 0 <= start < max_chars // 2:
            tail = tail[start + 2:]
        return "\u2026 " + tail.strip()

    @staticmethod
    def _split_summary(text: str, size: int) -> List[str]:
        """Split text into pieces of at most size characters, at sentence ends."""
        pieces: List[str] = []
        rest = text.strip()
        while len(rest) > size:
            cut = rest[:size]
            end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
            if end < size // 2:
                end = cut.rfind(" ")
            end = end + 1 if end > 0 else size
            pieces.append(rest[:end].strip())
            rest = rest[end:].strip()
        if rest:
            pieces.append(rest)
        return pieces

    async def _shorten_summary(self, text: str, limit: int, llm_chat: Any) -> str:
        """Shorten an over-limit summary, piece by piece, to about 3/4 of limit.

        Each piece keeps its place, so the oldest facts are condensed, not
        dropped. A piece whose model call fails is kept as it is; the caller
        caps what is still too long.
        """
        ratio = min(1.0, (limit * 0.75) / max(1, len(text)))
        shortened: List[str] = []
        for piece in self._split_summary(text, self._SUMMARY_SHORTEN_PIECE_CHARS):
            target = max(100, int(len(piece) * ratio))
            request = [
                {"role": "system", "content": _CONVERSATION_SUMMARY_SHORTEN_PROMPT.format(limit=target)},
                {"role": "user", "content": piece},
            ]
            try:
                shorter = self._clean_summary_text(await asyncio.to_thread(
                    llm_chat, request, 0.0, min(1800, target // 3 + 200),
                    call_site="memory_consolidate_retry",
                ))
            except Exception:
                shorter = ""
            shortened.append(shorter if shorter and len(shorter) < len(piece) else piece)
        return " ".join(shortened)

    def _clean_summary_text(self, raw: Optional[str]) -> str:
        """Model output as plain summary text; "" for errors, JSON or nothing."""
        text = self._strip_model_thinking(raw or "")
        if not text or text.startswith(("{", "[", "```")):
            return ""
        return re.sub(r"^(?:updated\s+)?summary\s*:\s*", "", text, flags=re.IGNORECASE).strip()

    @staticmethod
    def _cap_summary_text(text: str, limit: int) -> str:
        """Hard cap at limit characters, ending at a sentence when possible."""
        text = text.strip()
        if len(text) <= limit:
            return text
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("? "), cut.rfind("! "))
        if end >= limit // 2:
            return cut[: end + 1].strip()
        space = cut.rfind(" ")
        return (cut[:space] if space > 0 else cut).strip()

    async def _start_conversation_summary_hybrid(self) -> None:
        """Start the conversation-summary writer, or drain leftovers when off.

        Bounded by summary_hybrid_flush_timeout_s; never fails startup.
        """
        timeout = float(getattr(self.config, "summary_hybrid_flush_timeout_s", 20))
        if self.conversation_summary_hybrid_enabled:
            try:
                removed = await asyncio.wait_for(
                    self.conversation_summary_store.purge_clean(), timeout=timeout
                )
                logger.info(
                    "[CONV_SUMMARY_HYBRID] Enabled; dropped %d clean cached summaries", removed
                )
            except Exception as exc:
                logger.warning(
                    "[CONV_SUMMARY_HYBRID] Could not drop clean cached summaries at startup: %s",
                    exc,
                )
            self._conv_summary_persist_task = asyncio.create_task(
                self._conversation_summary_persist_worker()
            )
            return

        if not getattr(self.config, "summary_hybrid_drain_on_disable", False):
            return
        try:
            store = self.conversation_summary_store
            if not await asyncio.wait_for(store.pending_count(), timeout=timeout):
                return
            report = await asyncio.wait_for(store.drain(timeout), timeout=timeout + 5)
            logger.warning(
                "[CONV_SUMMARY_HYBRID] drain while disabled: %d persisted, %d left pending",
                report.count("persisted") + report.count("persisted_still_dirty"),
                report.remaining or 0,
            )
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] drain while disabled did not complete: %s", exc
            )

    async def _stop_conversation_summary_hybrid(self) -> None:
        """Stop the writer and write pending summaries (bounded)."""
        task = getattr(self, "_conv_summary_persist_task", None)
        self._conv_summary_persist_task = None
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if not self.conversation_summary_hybrid_enabled:
            return
        timeout = float(getattr(self.config, "summary_hybrid_flush_timeout_s", 20))
        try:
            report = await asyncio.wait_for(
                self.conversation_summary_store.flush(timeout), timeout=timeout + 5
            )
            log = logger.warning if report.remaining else logger.info
            log(
                "[CONV_SUMMARY_HYBRID] Shutdown flush: %d attempted, %s still pending",
                len(report.outcomes),
                report.remaining,
            )
        except Exception as exc:
            logger.warning("[CONV_SUMMARY_HYBRID] Shutdown flush did not complete: %s", exc)

    async def _conversation_summary_persist_worker(self) -> None:
        """Periodically write pending conversation summaries to Oracle."""
        interval = max(
            1, int(getattr(self.config, "conversation_summary_hybrid_persist_interval_s", 10))
        )
        store = self.conversation_summary_store
        logger.info("[CONV_SUMMARY_HYBRID] Summary writer started (every %ds)", interval)
        while not self._shutting_down:
            try:
                await asyncio.sleep(interval)
                if self._shutting_down:
                    break
                report = await store.persist_due()
                if report.outcomes:
                    logger.info(
                        "[CONV_SUMMARY_HYBRID] Writer pass: %s",
                        {o: report.count(o) for o in set(report.outcomes.values())},
                    )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("[CONV_SUMMARY_HYBRID] Writer pass failed: %s", exc)
