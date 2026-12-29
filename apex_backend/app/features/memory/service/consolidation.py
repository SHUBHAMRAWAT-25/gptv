"""MemoryManager: the background consolidation sweep and TTL purge.

Moved out of manager.py unchanged. MemoryManager inherits this class.
"""

import logging
import asyncio
import time
from typing import List

# Same logger as manager.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.service.manager")


class ConsolidationMixin:
    """Consolidation methods of MemoryManager."""

    async def _consolidation_sweep_worker(self) -> None:
        """Periodic background sweep: idle-conversation consolidation +
        optional stale-memory TTL purge.

        Fully decoupled from the request path - same lifecycle as
        _ingest_worker (started in start(), cancelled in stop()). A single
        slow/failed sweep iteration never blocks chat traffic.
        """
        logger.info("Consolidation sweep worker started")
        last_ttl_sweep = 0.0
        while not self._shutting_down:
            try:
                await asyncio.sleep(
                    self.config.memory_consolidation_sweep_interval_s
                )
                if self._shutting_down:
                    break

                if self.config.memory_consolidation_enabled and self.embeddings_client:
                    await self._run_consolidation_sweep()

                # if self.config.summary_enabled:
                #     await self.user_summary_service.run_persistence_sweep()

                if (
                    self.config.memory_ttl_days > 0
                    and time.time() - last_ttl_sweep > 3600
                ):
                    await self._run_ttl_purge()
                    last_ttl_sweep = time.time()

            except asyncio.CancelledError:
                logger.info("Consolidation sweep worker cancelled")
                break
            except Exception as exc:
                logger.error(
                    "Error in consolidation sweep worker: %s", exc, exc_info=True
                )

    async def _run_consolidation_sweep(self) -> None:
        """Find idle, unconsolidated conversations and consolidate each."""
        now = time.time()
        idle_cutoff_ms = int((now - self.config.memory_conversation_idle_s) * 1000)
        # Conversations whose last attempt did not complete are retried with
        # backoff, so a short sweep interval does not repeat model calls.
        # A new turn (different last_turn_ts) makes them eligible at once.
        attempts = getattr(self, "_consolidation_attempts", None)
        if attempts is None:
            attempts = self._consolidation_attempts = {}
        # Forget entries long past due (keeps the escalation while relevant).
        for cid in [c for c, (_, due, _) in attempts.items() if due + 900 <= now]:
            del attempts[cid]
        backing_off = sum(1 for _, due, _ in attempts.values() if due > now)
        batch_size = self.config.memory_consolidation_sweep_batch_size
        try:
            candidates = await self.oracle_dal.get_idle_unconsolidated_conversations(
                idle_cutoff_ms=idle_cutoff_ms,
                limit=batch_size + backing_off,
            )
        except Exception as exc:
            logger.warning("Failed to fetch idle conversations: %s", exc)
            return

        retry_base = max(1, int(getattr(self.config, "memory_consolidation_retry_s", 60)))
        processed = 0
        for candidate in candidates:
            cid = candidate["conversation_id"]
            previous = attempts.get(cid)
            if previous and previous[0] == candidate["last_turn_ts"] and previous[1] > now:
                continue
            if processed >= batch_size:
                break
            processed += 1
            count = previous[2] + 1 if previous and previous[0] == candidate["last_turn_ts"] else 1
            # Recorded before the attempt; a successful consolidation leaves
            # the candidate list, so the entry is never consulted again.
            attempts[cid] = (
                candidate["last_turn_ts"],
                now + min(retry_base * 2 ** (count - 1), 900),
                count,
            )
            try:
                await self._consolidate_conversation(
                    conversation_id=candidate["conversation_id"],
                    login_id=candidate["login_id"],
                    last_turn_ts=candidate["last_turn_ts"],
                )
            except Exception as exc:
                logger.warning(
                    "Consolidation failed for conversation=%s: %s",
                    candidate.get("conversation_id"),
                    exc,
                )

    async def _consolidate_conversation(
        self, conversation_id: str, login_id: str, last_turn_ts: int
    ) -> None:
        """Update an idle conversation's summary with its new turns.

        Merges the stored summary with the raw turns added since it was
        written (capped at memory_conversation_summary_max_chars), and
        supersedes any per-turn episodic summaries for this conversation
        with the one consolidated result - keeps retrieval candidates clean
        (one entry per conversation instead of one per turn).
        """
        # The stored summary is updated, not regenerated: it is merged with
        # the turns added since it was written (consolidated_through_ts_ms).
        # Each model request holds the summary plus one chunk of new turns,
        # so it fits the model's context window. Sending the full transcript
        # did not: the model silently lost the start of the conversation.
        try:
            existing = await self._load_conversation_summary(login_id, conversation_id)
        except Exception as exc:
            logger.warning(
                "Could not read the stored summary of conversation=%s; leaving it "
                "eligible for retry: %s", conversation_id, exc,
            )
            return
        if await self._is_deleted_conversation(login_id, conversation_id):
            await self.oracle_dal.mark_conversation_consolidated(conversation_id, last_turn_ts)
            return
        existing = existing or {}
        previous_text = str(existing.get("summary") or "").strip()
        since_ms = int(existing.get("consolidated_through_ts_ms") or 0) if previous_text else 0

        fetch_limit = 200
        try:
            turns = await self.oracle_dal.get_memories_by_conversation(
                conversation_id=conversation_id, login_id=login_id, limit=fetch_limit,
                after_timestamp_ms=since_ms or None,
            )
        except Exception as exc:
            logger.warning(
                "Failed to fetch Oracle turns for consolidation of %s: %s",
                conversation_id, exc,
            )
            return
        # Only user/assistant messages. Per-turn summaries (ROLE system) were
        # stored with MEMORY_TYPE NULL, which reads back as "turn".
        raw_turns = [
            t for t in turns
            if (t.memory_type or "turn") == "turn" and t.role in ("user", "assistant")
        ]
        if len(turns) >= fetch_limit and raw_turns:
            # More rows than fetched: the last turn may be incomplete, so it
            # is left for the next pass.
            last_ts = raw_turns[-1].timestamp_ms
            raw_turns = [t for t in raw_turns if t.timestamp_ms != last_ts] or raw_turns

        if not raw_turns:
            if previous_text and since_ms >= int(last_turn_ts or 0):
                await self.oracle_dal.mark_conversation_consolidated(conversation_id, last_turn_ts)
                logger.info(
                    "Conversation=%s has no turns after its stored summary; marked consolidated",
                    conversation_id,
                )
            else:
                logger.warning("No Oracle turns found for consolidation conversation=%s; leaving eligible for retry", conversation_id)
            return

        # New turns in order, whole turns only, at most
        # memory_consolidation_max_chars per pass; the rest follows next pass.
        max_chars = max(1, int(self.config.memory_consolidation_max_chars))
        transcript_lines: List[str] = []
        total_chars = 0
        through_ms = since_ms
        processed = 0
        index = 0
        while index < len(raw_turns):
            turn_ts = raw_turns[index].timestamp_ms
            group = []
            while index < len(raw_turns) and raw_turns[index].timestamp_ms == turn_ts:
                group.append(raw_turns[index])
                index += 1
            group_lines = []
            for turn in group:
                content = turn.content
                if hasattr(content, "read"):
                    content = content.read()
                content = str(content or "").strip()
                if content:
                    group_lines.append(f"{turn.role}: {content}")
            size = sum(len(line) + 1 for line in group_lines)
            if transcript_lines and total_chars + size > max_chars:
                break
            transcript_lines.extend(group_lines)
            total_chars += size
            processed += len(group)
            if turn_ts is not None:
                through_ms = int(turn_ts)

        if not transcript_lines:
            logger.warning("Empty transcript for consolidation conversation=%s; leaving eligible for retry", conversation_id)
            return

        summary = await self._merge_conversation_summary(
            conversation_id, previous_text, transcript_lines
        )
        if not summary:
            logger.warning("Empty conversation summary; leaving conversation=%s eligible for retry", conversation_id)
            return
        if await self._is_deleted_conversation(login_id, conversation_id):
            return  # deleted while the summary was being written
        data = {"topic": existing.get("topic")}
        source_turn_count = processed + (
            int(existing.get("source_turn_count") or 0) if previous_text else 0
        )
        try:
            saved = await self._save_conversation_summary(
                login_id=login_id,
                conversation_id=conversation_id,
                summary_content=summary,
                topic=data.get("topic"),
                source_turn_count=source_turn_count,
                consolidated_through_ts_ms=through_ms,
                summary_timestamp_ms=int(time.time() * 1000),
                model_name="memory-consolidation",
            )
            if not saved:
                logger.warning("Conversation summary not saved; leaving conversation=%s eligible for retry", conversation_id)
                return
        except Exception:
            logger.exception("Failed to save conversation summary for conversation=%s", conversation_id)
            return
        if summary:
            # Delete old summaries - prioritize Qdrant (primary) then Oracle (secondary)
            if self.qdrant_client:
                try:
                    await self.qdrant_client.delete_by_conversation(
                        conversation_id=conversation_id,
                        login_id=login_id,
                        memory_type="episodic_summary",
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed to clear prior Qdrant summaries for %s: %s",
                        conversation_id, exc,
                    )

            # Oracle is secondary - try to delete but don't fail if it fails
            try:
                await self.oracle_dal.delete_episodic_summaries_by_conversation(
                    conversation_id, login_id
                )
            except Exception as exc:
                logger.warning(
                    "Failed to clear prior Oracle summaries for %s: %s",
                    conversation_id, exc,
                )

            await self._upsert_episodic_summary(login_id, conversation_id, summary)

        # Not marked when turns are left for the next pass (through_ms is
        # then older than the conversation's last turn).
        await self.oracle_dal.mark_conversation_consolidated(
            conversation_id, through_ms
        )
        if through_ms < int(last_turn_ts or 0):
            # Progress was saved: the next sweep continues without backoff.
            getattr(self, "_consolidation_attempts", {}).pop(conversation_id, None)

        # Retain raw turns so later summaries can include earlier conversation.
        # Deleting them here would make a subsequent update overwrite the full
        # summary using only the turns created since the previous sweep.
        if self.config.memory_delete_raw_turns_after_consolidation:
            logger.warning(
                "Retaining raw turns for conversation=%s so future summaries can be updated safely",
                conversation_id,
            )

        logger.info(
            "Consolidated conversation=%s login=%s", conversation_id, login_id
        )

    async def _run_ttl_purge(self) -> None:
        """Hard-delete memories past config.memory_ttl_days (disabled at 0)."""
        cutoff_ms = int(
            (time.time() - self.config.memory_ttl_days * 86400) * 1000
        )

        # Purge from Qdrant first (primary storage)
        if self.qdrant_client:
            try:
                await self.qdrant_client.delete_older_than(
                    older_than_ms=cutoff_ms, memory_type="episodic_summary",
                )
                logger.info("Qdrant TTL purge completed (primary storage)")
            except Exception as exc:
                logger.warning("Qdrant TTL purge failed: %s", exc)

        # Purge from Oracle (secondary storage)
        try:
            deleted = await self.oracle_dal.delete_older_than(
                older_than_ms=cutoff_ms, memory_type="episodic_summary",
            )
            logger.info("Oracle TTL purge removed %d rows (secondary storage)", deleted)
        except Exception as exc:
            logger.warning("Oracle TTL purge failed: %s", exc)
