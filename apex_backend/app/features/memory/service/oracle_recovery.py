"""MemoryManager: the Oracle retry queue and recovery when Oracle was unreachable.

Moved out of manager.py unchanged. MemoryManager inherits this class.
"""

import logging
import asyncio
from typing import Any, Dict, Tuple
from app.features.memory.stores.dal import MemoryEntry, OracleDALError

# Same logger as manager.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.service.manager")


class OracleRecoveryMixin:
    """Oracle recovery methods of MemoryManager."""

    async def _oracle_recovery_worker(self) -> None:
        """Every oracle_recovery_interval_s: reconnect if needed, then retry failed writes."""
        interval = max(1, int(getattr(self.config, "oracle_recovery_interval_s", 30)))
        while not self._shutting_down:
            try:
                await asyncio.sleep(interval)
                await self._run_oracle_recovery()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("[ORACLE_RETRY] recovery round failed: %s", exc, exc_info=True)

    async def _run_oracle_recovery(self) -> Tuple[int, int]:
        """One round: create the pool if startup could not, then run due writes.

        Returns (done, failed) of the retried writes. Repeats full batches
        until nothing is due, so a backlog clears soon after Oracle is back.
        """
        dal = self.oracle_dal
        if not getattr(dal, "configured", False):
            return 0, 0
        if not dal._connected and not await dal.reconnect():
            return 0, 0
        batch = max(1, int(getattr(self.config, "oracle_retry_batch_size", 100)))
        handlers = {
            "turn": self._retry_turn_write,
            "profile_ops": self._retry_profile_ops,
            "profile_turn": self._retry_profile_update,
            "profile_facts": self._retry_profile_facts,
            "episodic_summary": self._retry_episodic_summary,
            "forget_conversation": self._retry_forget_conversation,
        }
        done = failed = 0
        while not self._shutting_down:
            round_done, round_failed = await self.oracle_retry_queue.run_due(handlers, batch)
            done, failed = done + round_done, failed + round_failed
            if round_failed or round_done < batch:
                break
        if done or failed:
            logger.info("[ORACLE_RETRY] round: %d write(s) done, %d still failing", done, failed)
        return done, failed

    async def _queue_if_unreachable(
        self, kind: str, payload: Dict[str, Any], exc: BaseException, what: str
    ) -> bool:
        """Queue a failed write when Oracle could not be reached; True if queued.

        Anything else (Oracle not configured, or the write rejected for its
        data) is logged: retrying would not help.
        """
        from app.features.memory.stores.oracle_retry_queue import is_oracle_unreachable

        if not getattr(self.oracle_dal, "configured", False):
            logger.warning("Oracle not configured - %s not stored", what)
            return False
        if not is_oracle_unreachable(exc):
            logger.error("Oracle rejected the write of %s, not retried: %s", what, exc)
            return False
        logger.warning("Oracle unreachable - %s queued for retry: %s", what, exc)
        return await self.oracle_retry_queue.add(kind, payload)

    @property
    def _profile_retry_enabled(self) -> bool:
        """Profile writes go to Oracle directly (hybrid store off) and can be retried."""
        return (
            not getattr(self.user_summary_service, "hybrid_enabled", False)
            and getattr(getattr(self, "oracle_dal", None), "configured", False)
        )

    async def _queue_profile_retry(
        self, login_id: str, exc: Any, kind: str, payload: Dict[str, Any]
    ) -> bool:
        """Queue a profile write that found Oracle unreachable.

        The validated changes when they were already worked out (no model
        call on retry); otherwise the input (kind, payload) to work them out
        once Oracle is back.
        """
        operations = getattr(exc, "operations", None)
        if operations:
            kind, payload = "profile_ops", {"login_id": login_id, "operations": operations}
        logger.warning(
            "[SESSION_SUMMARY] Oracle unreachable - %s for login=%s queued for retry: %s",
            kind, login_id, exc,
        )
        return await self.oracle_retry_queue.add(kind, payload)

    async def _retry_turn_write(self, payload: Dict[str, Any]) -> bool:
        await self._write_turn_to_oracle(**payload)
        return True

    async def _retry_profile_update(self, payload: Dict[str, Any]) -> bool:
        """Work the queued turn's profile update out on the current profile."""
        from app.features.memory.summaries.user_summary import ProfileOracleUnavailable

        try:
            await self.user_summary_service.update_from_turn(
                login_id=payload["login_id"],
                human_message=payload["human_message"],
                ai_message=payload["ai_message"],
                raise_on_oracle_failure=True,
                **{key: payload[key] for key in ("previous_exchange", "extracted_facts")
                   if payload.get(key)},
            )
        except ProfileOracleUnavailable as exc:
            if exc.operations:
                # Worked out, only the write failed: keep the result, so the
                # next retry does not call the model again.
                await self._queue_profile_retry(payload["login_id"], exc, "profile_turn", payload)
                return True
            logger.warning("[ORACLE_RETRY] profile update for login=%s still failing: %s",
                           payload.get("login_id"), exc)
            return False
        return True  # written, or nothing to change: done either way

    async def _retry_profile_ops(self, payload: Dict[str, Any]) -> bool:
        """Apply queued, validated profile changes to the current profile."""
        from app.features.memory.summaries.user_summary import ProfileOracleUnavailable

        try:
            await self.user_summary_service.apply_operations(
                payload["login_id"], payload.get("operations") or []
            )
        except ProfileOracleUnavailable as exc:
            logger.warning("[ORACLE_RETRY] profile changes for login=%s still failing: %s",
                           payload.get("login_id"), exc)
            return False
        return True

    async def _retry_profile_facts(self, payload: Dict[str, Any]) -> bool:
        """Save queued extracted facts (the profile fallback) to the current profile."""
        from app.features.memory.summaries.user_summary import ProfileOracleUnavailable

        try:
            await self.user_summary_service.update_from_profile_facts(
                login_id=payload["login_id"],
                profile_facts=payload.get("profile_facts") or [],
                raise_on_oracle_failure=True,
            )
        except ProfileOracleUnavailable as exc:
            if exc.operations:
                await self._queue_profile_retry(payload["login_id"], exc, "profile_facts", payload)
                return True
            logger.warning("[ORACLE_RETRY] profile facts for login=%s still failing: %s",
                           payload.get("login_id"), exc)
            return False
        return True

    async def _retry_episodic_summary(self, payload: Dict[str, Any]) -> bool:
        await self._write_episodic_summary_to_oracle(payload)
        return True

    async def _write_episodic_summary_to_oracle(self, entry: Dict[str, Any]) -> None:
        """Write the Oracle copy of a conversation summary; raises on failure.

        Safe to repeat: the message id is fixed, so a copy an earlier
        attempt committed (ORA-00001) counts as written.
        """
        if not self.oracle_dal._connected:
            raise OracleDALError("Oracle connection not available")
        try:
            await self.oracle_dal.store_batch_memories([
                MemoryEntry(
                    message_id=entry["message_id"],
                    conversation_id=entry["conversation_id"],
                    login_id=entry["login_id"],
                    role="system",
                    content=entry["content"],
                    sequence_no=0,
                    embedding_dim=entry["embedding_dim"],
                    memory_type="episodic_summary",
                    model_name="episodic-summary-extractor",
                    timestamp_ms=entry["timestamp_ms"],
                )
            ])
        except OracleDALError as exc:
            if "ORA-00001" not in str(exc):
                raise
