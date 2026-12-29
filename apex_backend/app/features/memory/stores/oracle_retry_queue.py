"""Oracle writes that failed because Oracle could not be reached, kept in
Redis and written once it is reachable again.

Only "Oracle unreachable" failures are queued (is_oracle_unreachable): a
write rejected for its data would fail again, so it is logged and dropped.
The same rule applies to every retry.

Used for the writes that have no other way to catch up after an Oracle
outage (the hybrid profile and conversation-summary stores have their own
Redis-first writers; the consolidation sweep redoes its own work):

  "turn"              one chat turn's messages (EM_MESSAGE_EMBEDDINGS) and
                      the conversation's activity time (EM_CONVERSATION_STATE);
  "profile_ops"       validated profile changes (EM_USER_SUMMARY, hybrid
                      profile store off), applied to the then-current
                      profile: no model call is repeated;
  "profile_turn"      a turn whose profile update could not start because
                      the stored profile could not be read: worked out once
                      Oracle is back (never on a profile that was not read);
  "profile_facts"     extracted facts for the profile fallback, same rule;
  "episodic_summary"  the Oracle copy of a conversation summary
                      (EM_MESSAGE_EMBEDDINGS, MEMORY_TYPE episodic_summary);
  "forget_conversation"  the rows of a chat the user deleted (deletion.py).

MemoryManager runs due entries every oracle_recovery_interval_s while Oracle
is connected. A failed attempt is retried after retry_base_s, doubling up to
retry_max_s; entries never expire, so nothing is lost however long the
outage lasts. Before an attempt the entry is moved to its next retry time,
so a crash during the attempt cannot lose it, and two workers rarely take
the same entry (if they do, the writes are idempotent).

Redis keys:
  oracle_retry:due    sorted set  entry id -> next attempt (epoch seconds)
  oracle_retry:items  hash        entry id -> {"kind", "payload", "attempts", "queued_ms"}
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

DUE_KEY = "oracle_retry:due"
ITEMS_KEY = "oracle_retry:items"

TURN = "turn"
PROFILE_OPS = "profile_ops"
PROFILE_TURN = "profile_turn"
PROFILE_FACTS = "profile_facts"
EPISODIC_SUMMARY = "episodic_summary"

# A handler returns True when the entry is done (written, or nothing left
# to write) and False when Oracle is still unreachable. An exception is
# retried when is_oracle_unreachable says so; otherwise the entry is dropped.
Handler = Callable[[Dict[str, Any]], Awaitable[bool]]

# Errors meaning Oracle could not be reached (network, listener, instance
# down or starting, connection lost or timed out, no pooled connection).
UNREACHABLE_MARKERS = (
    "Oracle connection not available",
    # python-oracledb thin / thick driver
    "DPY-1001", "DPY-4011", "DPY-4005", "DPY-6000", "DPY-6001", "DPY-6002",
    "DPY-6003", "DPY-6005", "DPI-1010", "DPI-1067", "DPI-1080",
    # server / Oracle Net
    "ORA-00028", "ORA-01012", "ORA-01033", "ORA-01034", "ORA-01089",
    "ORA-01092", "ORA-02396", "ORA-03113", "ORA-03114", "ORA-03135",
    "ORA-12152", "ORA-12153", "ORA-12170", "ORA-12505", "ORA-12514",
    "ORA-12516", "ORA-12519", "ORA-12520", "ORA-12521", "ORA-12526",
    "ORA-12527", "ORA-12528", "ORA-12537", "ORA-12541", "ORA-12543",
    "ORA-12545", "ORA-12547", "ORA-12560", "ORA-12571", "ORA-25408",
)


def is_oracle_unreachable(exc: BaseException) -> bool:
    """True when exc (or an exception it wraps) means Oracle could not be reached."""
    seen = 0
    while exc is not None and seen < 10:
        if isinstance(exc, (ConnectionError, TimeoutError, asyncio.TimeoutError)):
            return True
        text = str(exc)
        if any(marker in text for marker in UNREACHABLE_MARKERS):
            return True
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return False


class OracleRetryQueue:
    def __init__(
        self,
        redis_factory: Callable[[], Any],
        retry_base_s: float = 30,
        retry_max_s: float = 900,
        clock: Callable[[], float] = time.time,
    ):
        self._redis = redis_factory
        self.retry_base_s = max(1.0, float(retry_base_s))
        self.retry_max_s = max(self.retry_base_s, float(retry_max_s))
        self._clock = clock

    async def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(fn, *args)

    def _delay(self, attempts: int) -> float:
        return min(self.retry_base_s * (2 ** min(max(attempts - 1, 0), 16)), self.retry_max_s)

    async def add(self, kind: str, payload: Dict[str, Any]) -> bool:
        """Queue a failed write; first retry after retry_base_s. False if Redis failed."""
        entry_id = uuid.uuid4().hex
        entry = {"kind": kind, "payload": payload, "attempts": 0,
                 "queued_ms": int(self._clock() * 1000)}

        def write() -> None:
            with self._redis().pipeline(transaction=True) as pipe:
                pipe.hset(ITEMS_KEY, entry_id, json.dumps(entry, ensure_ascii=False))
                pipe.zadd(DUE_KEY, {entry_id: self._clock() + self.retry_base_s})
                pipe.execute()

        try:
            await self._run(write)
        except Exception as exc:
            logger.error("[ORACLE_RETRY] could not queue a %s write (lost): %s", kind, exc)
            return False
        logger.warning("[ORACLE_RETRY] queued %s write %s for retry", kind, entry_id)
        return True

    async def pending(self) -> int:
        return int(await self._run(lambda: self._redis().zcard(DUE_KEY)) or 0)

    async def run_due(self, handlers: Dict[str, Handler], limit: int = 100) -> Tuple[int, int]:
        """Attempt up to limit due entries, oldest due first: (done, failed).

        done counts entries removed (written, or dropped as rejected).
        Stops at the first "unreachable" failure: Oracle is most likely
        still down, and the other entries keep their place.
        """
        def due_ids() -> list:
            return self._redis().zrangebyscore(DUE_KEY, "-inf", self._clock(), start=0, num=limit)

        done = failed = 0
        for raw_id in await self._run(due_ids) or []:
            entry_id = raw_id.decode() if isinstance(raw_id, bytes) else str(raw_id)
            raw = await self._run(lambda: self._redis().hget(ITEMS_KEY, entry_id))
            entry = _decode(raw)
            if entry is None:
                await self._run(lambda: self._redis().zrem(DUE_KEY, entry_id))
                continue
            attempts = int(entry.get("attempts") or 0) + 1
            next_due = self._clock() + self._delay(attempts)
            # Reschedule first: a crash during the attempt keeps the entry.
            await self._run(lambda: self._redis().zadd(DUE_KEY, {entry_id: next_due}))

            handler = handlers.get(entry.get("kind"))
            ok = dropped = False
            if handler is None:
                logger.error("[ORACLE_RETRY] no handler for %s write %s; kept",
                             entry.get("kind"), entry_id)
            else:
                try:
                    ok = bool(await handler(entry.get("payload") or {}))
                except Exception as exc:
                    if is_oracle_unreachable(exc):
                        logger.warning("[ORACLE_RETRY] %s write %s failed, Oracle unreachable: %s",
                                       entry.get("kind"), entry_id, exc)
                    else:
                        # Oracle answered and refused the write: retrying
                        # cannot help.
                        dropped = True
                        logger.error("[ORACLE_RETRY] %s write %s rejected by Oracle, dropped: %s",
                                     entry.get("kind"), entry_id, exc)
            if ok or dropped:
                def remove() -> None:
                    with self._redis().pipeline(transaction=True) as pipe:
                        pipe.zrem(DUE_KEY, entry_id)
                        pipe.hdel(ITEMS_KEY, entry_id)
                        pipe.execute()

                await self._run(remove)
                done += 1
                if ok:
                    logger.info("[ORACLE_RETRY] %s write %s done after %d attempt(s)",
                                entry.get("kind"), entry_id, attempts)
                continue

            entry["attempts"] = attempts
            await self._run(lambda: self._redis().hset(
                ITEMS_KEY, entry_id, json.dumps(entry, ensure_ascii=False)))
            failed += 1
            logger.warning("[ORACLE_RETRY] %s write %s still failing (attempt %d); next in %ds",
                           entry.get("kind"), entry_id, attempts, int(self._delay(attempts)))
            break
        return done, failed


def _decode(raw: Any) -> Optional[Dict[str, Any]]:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    try:
        entry = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return entry if isinstance(entry, dict) else None
