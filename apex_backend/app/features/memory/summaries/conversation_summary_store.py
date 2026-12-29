"""Hybrid Redis + Oracle storage for conversation summaries.

The durable table is EM_EPISODIC_SUMMARIES (one row per LOGIN_ID +
CONVERSATION_ID, written by the idle-conversation consolidation). This is the
same Redis-first approach summary_store.py uses for the EM_USER_SUMMARY
profile, applied per conversation.

Off unless CONVERSATION_SUMMARY_HYBRID_ENABLED=true
(config.conversation_summary_hybrid_enabled). When off, consolidation writes
Oracle directly and the chat context reads Oracle, exactly as before.

When on:
  * Redis holds each user's latest N summaries
    (CONVERSATION_SUMMARY_CACHE_LIMIT, default 20), ordered by conversation
    activity. The first read for a user (and any read after the cached
    window expired or became incomplete) loads the latest N rows from
    Oracle. Oracle rows never replace a Redis copy that is unpersisted or
    consolidated through a later turn.
  * A new or updated summary is written to Redis first (WATCH/MULTI): it
    gets a new revision, is marked dirty and has no TTL.
  * A background writer persists dirty summaries to Oracle under a
    per-summary lock. Writes are fenced: the Oracle row must still match the
    token read before the Redis snapshot was taken. A summary consolidated
    through an earlier turn than the stored row is never written; the Redis
    copy is dropped instead so the next read uses Oracle. The dirty mark is
    cleared only if the revision is still the one written. Failures keep the
    summary dirty and retry with backoff.
  * Once persisted, a summary gets the cache TTL
    (CONVERSATION_SUMMARY_CACHE_TTL_S, default 24h). The rolling window
    drops only the oldest persisted summaries; unpersisted ones are never
    trimmed and never expire.
  * Records are keyed by login and conversation and carry both ids; a record
    whose ids do not match the key is ignored (user isolation).

Redis keys (login and conversation ids percent-encoded):
  conv_summary_hybrid:item:<login>:<conv>  summary record JSON
  conv_summary_hybrid:index:<login>        sorted set conv -> activity ms
  conv_summary_hybrid:pending:<login>      set of unpersisted conv ids
  conv_summary_hybrid:loaded:<login>       marker: window loaded from Oracle
  conv_summary_hybrid:lock:<login>:<conv>  writer lock token
  conv_summary_hybrid:dirty                sorted set [login, conv] -> due time
  conv_summary_hybrid:failures             hash [login, conv] -> failed writes
  conv_summary_hybrid:revseq               revision counter

Redis requirements and the rollback procedure are those of summary_store.py,
with CONVERSATION_SUMMARY_HYBRID_ENABLED as the flag and
"conv_summary_hybrid:dirty" as the pending set. With the flag off, startup
writes leftover pending summaries when SUMMARY_HYBRID_DRAIN_ON_DISABLE is on.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote, unquote

from redis.exceptions import WatchError

from app.features.memory.summaries.summary_store import (
    COMMITTED,
    CONFLICT,
    FAILED,
    LOCKED,
    LOST,
    PERSISTED,
    PERSISTED_STILL_DIRTY,
    RACE_LOST,
    UNCHANGED,
    CommitResult,
    PersistReport,
    ProfileStoreError,
)

logger = logging.getLogger(__name__)

KEY_PREFIX = "conv_summary_hybrid"
DIRTY_KEY = f"{KEY_PREFIX}:dirty"
FAILURES_KEY = f"{KEY_PREFIX}:failures"
REVSEQ_KEY = f"{KEY_PREFIX}:revseq"
_RETRY_MAX_S = 900

STALE = "stale"            # commit: Redis already holds a later summary; nothing written
SUPERSEDED = "superseded"  # persist: Oracle holds a later summary; Redis copy dropped

# Fields that make two summaries of one conversation different.
CONTENT_FIELDS = (
    "summary", "topic", "source_turn_count", "consolidated_through_ts_ms", "model_name",
)


class ConversationSummaryStoreError(ProfileStoreError):
    """Redis storage failed; the summary was not written to Redis."""


def _q(value: str) -> str:
    return quote(str(value), safe="")


def item_key(login_id: str, conversation_id: str) -> str:
    return f"{KEY_PREFIX}:item:{_q(login_id)}:{_q(conversation_id)}"


def index_key(login_id: str) -> str:
    return f"{KEY_PREFIX}:index:{_q(login_id)}"


def pending_key(login_id: str) -> str:
    return f"{KEY_PREFIX}:pending:{_q(login_id)}"


def loaded_key(login_id: str) -> str:
    return f"{KEY_PREFIX}:loaded:{_q(login_id)}"


def lock_key(login_id: str, conversation_id: str) -> str:
    return f"{KEY_PREFIX}:lock:{_q(login_id)}:{_q(conversation_id)}"


def dirty_member(login_id: str, conversation_id: str) -> str:
    return json.dumps([login_id, conversation_id], ensure_ascii=False)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def build_record(
    login_id: str,
    conversation_id: str,
    summary: str,
    topic: Optional[str],
    source_turn_count: int,
    consolidated_through_ts_ms: int,
    summary_timestamp_ms: int,
    model_name: Optional[str] = None,
    activity_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """A summary record as stored in Redis (rev is set on commit)."""
    through = _as_int(consolidated_through_ts_ms)
    return {
        "login_id": login_id,
        "conversation_id": conversation_id,
        "summary": (summary or "").strip(),
        "topic": (topic or "").strip() or None,
        "source_turn_count": _as_int(source_turn_count),
        "consolidated_through_ts_ms": through,
        "summary_timestamp_ms": _as_int(summary_timestamp_ms),
        "model_name": model_name,
        "activity_ms": _as_int(activity_ms, through) if activity_ms is not None else through,
        "rev": 0,
    }


def record_from_row(login_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
    """Convert an OracleDAL conversation-summary row into a clean record."""
    return build_record(
        login_id,
        row["conversation_id"],
        row.get("summary") or "",
        row.get("topic"),
        row.get("source_turn_count") or 0,
        row.get("consolidated_through_ts_ms") or 0,
        row.get("summary_timestamp_ms") or 0,
        row.get("model_name"),
        row.get("activity_ms"),
    )


def decode_record(
    raw: Optional[str], login_id: str, conversation_id: str
) -> Optional[Dict[str, Any]]:
    """Parse a cached record; None when absent, invalid or not this user's."""
    if raw is None:
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    if (
        not isinstance(record, dict)
        or record.get("login_id") != login_id
        or record.get("conversation_id") != conversation_id
        or not isinstance(record.get("summary"), str)
        or not record["summary"].strip()
    ):
        return None
    record["consolidated_through_ts_ms"] = _as_int(record.get("consolidated_through_ts_ms"))
    record["activity_ms"] = _as_int(record.get("activity_ms"))
    record["rev"] = _as_int(record.get("rev"))
    return record


def _newest_first(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(
        records, key=lambda r: (r["activity_ms"], r["conversation_id"]), reverse=True
    )


@dataclass
class WindowResult:
    summaries: List[Dict[str, Any]]  # newest conversation activity first
    source: str  # "redis" | "oracle" | "redis_partial" | "none"


class HybridConversationSummaryStore:
    """Redis-first conversation summaries with fenced background writes.

    Redis calls are synchronous redis-py calls run in a worker thread.
    """

    def __init__(
        self,
        *,
        oracle_dal: Any,
        redis_factory: Callable[[], Any],
        window_size: int = 20,
        ttl_s: int = 86400,
        persist_delay_s: int = 15,
        retry_base_s: int = 10,
        lock_ttl_s: int = 30,
        commit_retries: int = 5,
        batch_size: int = 50,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.oracle_dal = oracle_dal
        self._redis_factory = redis_factory
        self.window_size = max(1, int(window_size))
        self.ttl_s = max(1, int(ttl_s))
        self.persist_delay_s = max(0, int(persist_delay_s))
        self.retry_base_s = max(1, int(retry_base_s))
        self.lock_ttl_ms = max(1000, int(lock_ttl_s) * 1000)
        self.commit_retries = max(1, int(commit_retries))
        self.batch_size = max(1, int(batch_size))
        self._clock = clock

    @classmethod
    def from_config(
        cls, config: Any, *, oracle_dal: Any, redis_factory: Callable[[], Any]
    ) -> "HybridConversationSummaryStore":
        def setting(name: str, default: int) -> int:
            return int(getattr(config, name, default))

        return cls(
            oracle_dal=oracle_dal,
            redis_factory=redis_factory,
            window_size=setting("conversation_summary_cache_limit", 20),
            ttl_s=setting("conversation_summary_cache_ttl_s", 86400),
            persist_delay_s=setting("conversation_summary_hybrid_persist_delay_s", 15),
            retry_base_s=setting("conversation_summary_hybrid_persist_interval_s", 10),
            lock_ttl_s=setting("summary_hybrid_lock_ttl_s", 30),
            commit_retries=setting("summary_hybrid_commit_retries", 5),
            batch_size=setting("summary_hybrid_persist_batch_size", 50),
        )

    async def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(fn, *args)

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    async def get_window(self, login_id: str) -> WindowResult:
        """The user's latest summaries, newest conversation activity first.

        Never raises. Redis first; a missing or incomplete window is loaded
        from Oracle and cached. Redis down: Oracle only, nothing cached.
        Oracle down: whatever Redis holds.
        """
        try:
            complete, cached = await self._run(self._read_window, login_id)
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Redis read failed for login=%s; reading Oracle: %s",
                login_id, exc,
            )
            try:
                rows = await self.oracle_dal.list_recent_conversation_summary_states(
                    login_id, self.window_size
                )
            except Exception as oracle_exc:
                logger.warning(
                    "[CONV_SUMMARY_HYBRID] Oracle read failed for login=%s: %s",
                    login_id, oracle_exc,
                )
                return WindowResult([], "none")
            return WindowResult(
                _newest_first([record_from_row(login_id, row) for row in rows]), "oracle"
            )

        if complete:
            return WindowResult(cached, "redis")

        try:
            rows = await self.oracle_dal.list_recent_conversation_summary_states(
                login_id, self.window_size
            )
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Oracle read failed for login=%s; using %d cached: %s",
                login_id, len(cached), exc,
            )
            return WindowResult(cached, "redis_partial")

        records = [record_from_row(login_id, row) for row in rows]
        try:
            await self._run(self._load_records, login_id, records, True)
            _complete, merged = await self._run(self._read_window, login_id)
            return WindowResult(merged, "oracle")
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Caching the Oracle window failed for login=%s: %s",
                login_id, exc,
            )
            by_id = {r["conversation_id"]: r for r in records}
            by_id.update({r["conversation_id"]: r for r in cached})  # Redis wins
            return WindowResult(
                _newest_first(list(by_id.values()))[: self.window_size], "oracle"
            )

    async def warm(self, login_id: str) -> WindowResult:
        """Login-time load: same as get_window (reuses a valid cached window)."""
        return await self.get_window(login_id)

    async def get_summary(
        self, login_id: str, conversation_id: str, *, strict: bool = False
    ) -> Optional[Dict[str, Any]]:
        """One conversation's summary: Redis, then Oracle (cached).

        Never raises unless strict: then an Oracle read failure raises
        ConversationSummaryStoreError instead of returning None, so a
        failure is never taken for "no summary yet".
        """
        redis_ok = True
        try:
            raw = await self._run(
                lambda: self._redis_factory().get(item_key(login_id, conversation_id))
            )
            record = decode_record(raw, login_id, conversation_id)
            if record is not None:
                return record
        except Exception as exc:
            redis_ok = False
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Redis read failed for login=%s conversation=%s: %s",
                login_id, conversation_id, exc,
            )
        try:
            row = await self.oracle_dal.get_conversation_summary_state(
                login_id, conversation_id
            )
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Oracle read failed for login=%s conversation=%s: %s",
                login_id, conversation_id, exc,
            )
            if strict:
                raise ConversationSummaryStoreError(f"Oracle read failed: {exc}") from exc
            return None
        if not row or not (row.get("summary") or "").strip():
            return None
        record = record_from_row(login_id, row)
        if redis_ok:
            try:
                await self._run(self._load_records, login_id, [record], False)
            except Exception as exc:
                logger.debug("[CONV_SUMMARY_HYBRID] Cache backfill failed: %s", exc)
        return record

    def _read_window(self, login_id: str) -> Tuple[bool, List[Dict[str, Any]]]:
        """(complete, records): complete when loaded from Oracle and no item is missing."""
        r = self._redis_factory()
        with r.pipeline(transaction=True) as pipe:
            pipe.exists(loaded_key(login_id))
            pipe.zrevrange(index_key(login_id), 0, -1)
            loaded, conversation_ids = pipe.execute()
        raws = r.mget([item_key(login_id, c) for c in conversation_ids]) if conversation_ids else []
        records: List[Dict[str, Any]] = []
        missing = 0
        for conversation_id, raw in zip(conversation_ids, raws):
            record = decode_record(raw, login_id, conversation_id)
            if record is None:
                missing += 1
            else:
                records.append(record)
        return bool(loaded) and missing == 0, _newest_first(records)[: self.window_size]

    def _load_records(
        self, login_id: str, records: List[Dict[str, Any]], mark_loaded: bool
    ) -> None:
        """Cache Oracle records; never replace unpersisted or later Redis copies."""
        r = self._redis_factory()
        for record in records:
            self._backfill_one(r, login_id, record)
        if mark_loaded:
            r.set(loaded_key(login_id), "1", ex=self.ttl_s)
        self._trim(login_id)
        # The index expires with the cached copies unless a summary is
        # pending (a concurrent commit changes the pending set: no expiry).
        with r.pipeline(transaction=True) as pipe:
            try:
                pipe.watch(pending_key(login_id))
                if not pipe.scard(pending_key(login_id)):
                    pipe.multi()
                    pipe.expire(index_key(login_id), self.ttl_s)
                    pipe.execute()
                else:
                    pipe.unwatch()
            except WatchError:
                pass

    def _backfill_one(self, r: Any, login_id: str, record: Dict[str, Any]) -> bool:
        conversation_id = record["conversation_id"]
        ikey, pkey, idx = item_key(login_id, conversation_id), pending_key(login_id), index_key(login_id)
        with r.pipeline(transaction=True) as pipe:
            try:
                pipe.watch(ikey, pkey)
                current = decode_record(pipe.get(ikey), login_id, conversation_id)
                keep = bool(pipe.sismember(pkey, conversation_id)) or (
                    current is not None
                    and current["consolidated_through_ts_ms"] >= record["consolidated_through_ts_ms"]
                )
                pipe.multi()
                if keep:
                    if current is not None:
                        pipe.zadd(idx, {conversation_id: current["activity_ms"]})
                else:
                    pipe.set(ikey, json.dumps(record, ensure_ascii=False), ex=self.ttl_s)
                    pipe.zadd(idx, {conversation_id: record["activity_ms"]})
                pipe.execute()
                return not keep
            except WatchError:
                return False

    def _trim(self, login_id: str) -> int:
        """Drop the oldest persisted summaries beyond the window size."""
        r = self._redis_factory()
        idx, pkey = index_key(login_id), pending_key(login_id)
        removed = 0
        for conversation_id in r.zrevrange(idx, self.window_size, -1):
            ikey = item_key(login_id, conversation_id)
            with r.pipeline(transaction=True) as pipe:
                try:
                    pipe.watch(ikey, pkey)
                    if pipe.sismember(pkey, conversation_id):
                        pipe.unwatch()  # unpersisted: never trimmed
                        continue
                    pipe.multi()
                    pipe.zrem(idx, conversation_id)
                    pipe.delete(ikey)
                    pipe.execute()
                    removed += 1
                except WatchError:
                    continue
        return removed

    # ------------------------------------------------------------------
    # Updates
    # ------------------------------------------------------------------

    async def commit(
        self, login_id: str, conversation_id: str, record: Dict[str, Any]
    ) -> CommitResult:
        """Write a new or updated summary to Redis and mark it for Oracle.

        Returns COMMITTED, UNCHANGED (same content cached), STALE (Redis holds
        a summary consolidated through a later turn) or RACE_LOST. Raises
        ConversationSummaryStoreError on Redis failure; nothing is written then.
        """
        if record.get("login_id") != login_id or record.get("conversation_id") != conversation_id:
            raise ValueError("record does not belong to this login and conversation")
        if not (record.get("summary") or "").strip():
            raise ValueError("empty conversation summary")
        attempts = 0
        while attempts < self.commit_retries:
            attempts += 1
            try:
                status, revision = await self._run(
                    self._commit_once, login_id, conversation_id, record
                )
            except WatchError:
                logger.info(
                    "[CONV_SUMMARY_HYBRID] Concurrent update for login=%s conversation=%s; "
                    "retrying (attempt %d)", login_id, conversation_id, attempts,
                )
                continue
            except Exception as exc:
                raise ConversationSummaryStoreError(f"Redis update failed: {exc}") from exc
            if status == COMMITTED:
                try:
                    await self._run(self._trim, login_id)
                except Exception as exc:
                    logger.debug("[CONV_SUMMARY_HYBRID] Trim failed for login=%s: %s", login_id, exc)
            return CommitResult(status, revision, attempts)
        logger.warning(
            "[CONV_SUMMARY_HYBRID] Gave up after %d concurrent attempts for login=%s conversation=%s",
            attempts, login_id, conversation_id,
        )
        return CommitResult(RACE_LOST, None, attempts)

    def _commit_once(
        self, login_id: str, conversation_id: str, record: Dict[str, Any]
    ) -> Tuple[str, Optional[int]]:
        r = self._redis_factory()
        ikey, idx = item_key(login_id, conversation_id), index_key(login_id)
        # Globally unique revisions: a recreated item never reuses an old one.
        revision = int(r.incr(REVSEQ_KEY))
        with r.pipeline(transaction=True) as pipe:
            pipe.watch(ikey)
            current = decode_record(pipe.get(ikey), login_id, conversation_id)
            if current is not None:
                if current["consolidated_through_ts_ms"] > _as_int(record.get("consolidated_through_ts_ms")):
                    pipe.unwatch()
                    return STALE, current["rev"]
                if all(current.get(f) == record.get(f) for f in CONTENT_FIELDS):
                    pipe.unwatch()
                    return UNCHANGED, current["rev"]
            stored = dict(record, rev=revision)
            pipe.multi()
            pipe.set(ikey, json.dumps(stored, ensure_ascii=False))  # no TTL while dirty
            pipe.zadd(idx, {conversation_id: _as_int(stored.get("activity_ms"))})
            pipe.persist(idx)
            pipe.sadd(pending_key(login_id), conversation_id)
            pipe.zadd(
                DIRTY_KEY,
                {dirty_member(login_id, conversation_id): self._clock() + self.persist_delay_s},
                nx=True,
            )
            pipe.execute()
        return COMMITTED, revision

    # ------------------------------------------------------------------
    # Persistence to Oracle
    # ------------------------------------------------------------------

    async def pending_count(self) -> int:
        return int(await self._run(lambda: self._redis_factory().zcard(DIRTY_KEY)))

    async def persist_due(self, limit: Optional[int] = None) -> PersistReport:
        """Write summaries whose due time has passed."""
        now = self._clock()
        members = await self._run(
            lambda: self._redis_factory().zrangebyscore(
                DIRTY_KEY, "-inf", now, start=0, num=limit or self.batch_size
            )
        )
        report = PersistReport()
        for member in members:
            report.outcomes[member] = await self._persist_safely(member)
        return report

    async def flush(self, timeout_s: Optional[float] = None) -> PersistReport:
        """Write every pending summary now, until done or timeout_s passes."""
        report = PersistReport()
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        attempted: set = set()
        while True:
            members = await self._run(lambda: self._redis_factory().zrange(DIRTY_KEY, 0, -1))
            todo = [m for m in members if m not in attempted]
            if not todo:
                break
            for member in todo:
                if deadline is not None and time.monotonic() >= deadline:
                    report.remaining = await self.pending_count()
                    return report
                attempted.add(member)
                report.outcomes[member] = await self._persist_safely(member)
        report.remaining = await self.pending_count()
        return report

    async def _persist_safely(self, member: str) -> str:
        try:
            login_id, conversation_id = json.loads(member)
        except (ValueError, TypeError):
            logger.error("[CONV_SUMMARY_HYBRID] Unreadable pending entry %r; removed", member)
            await self._run(lambda: self._redis_factory().zrem(DIRTY_KEY, member))
            return FAILED
        try:
            return await self.persist_one(login_id, conversation_id)
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Persist failed for login=%s conversation=%s: %s",
                login_id, conversation_id, exc,
            )
            try:
                await self._run(self._mark_failed, member)
            except Exception:
                pass
            return FAILED

    async def persist_one(self, login_id: str, conversation_id: str) -> str:
        token = uuid.uuid4().hex
        if not await self._run(self._acquire_lock, login_id, conversation_id, token):
            return LOCKED
        try:
            return await self._persist_locked(login_id, conversation_id)
        finally:
            try:
                await self._run(self._release_lock, login_id, conversation_id, token)
            except Exception as exc:
                logger.debug("[CONV_SUMMARY_HYBRID] Lock release failed: %s", exc)

    async def _persist_locked(self, login_id: str, conversation_id: str) -> str:
        member = dirty_member(login_id, conversation_id)
        # Fence read BEFORE the snapshot (see summary_store._persist_locked).
        try:
            fence = await self.oracle_dal.get_conversation_summary_fence(login_id, conversation_id)
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Oracle fence read failed for login=%s conversation=%s: %s",
                login_id, conversation_id, exc,
            )
            await self._run(self._mark_failed, member)
            return FAILED

        raw = await self._run(
            lambda: self._redis_factory().get(item_key(login_id, conversation_id))
        )
        if raw is None:
            logger.error(
                "[CONV_SUMMARY_HYBRID] Pending summary missing from Redis for login=%s "
                "conversation=%s; its unpersisted update is lost (check Redis "
                "eviction/persistence)", login_id, conversation_id,
            )
            await self._run(self._finish, login_id, conversation_id, None, False)
            return LOST
        record = decode_record(raw, login_id, conversation_id)
        if record is None:
            logger.error(
                "[CONV_SUMMARY_HYBRID] Cached summary for login=%s conversation=%s is "
                "invalid; not written", login_id, conversation_id,
            )
            await self._run(self._mark_failed, member)
            return FAILED

        try:
            outcome = await self.oracle_dal.write_conversation_summary_fenced(
                login_id, conversation_id, record, fence
            )
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Oracle write failed for login=%s conversation=%s: %s",
                login_id, conversation_id, exc,
            )
            await self._run(self._mark_failed, member)
            return FAILED

        if outcome == getattr(self.oracle_dal, "SUMMARY_WRITE_CONFLICT", "conflict"):
            logger.info(
                "[CONV_SUMMARY_HYBRID] Oracle row changed during write for login=%s "
                "conversation=%s; will retry", login_id, conversation_id,
            )
            await self._run(self._reschedule, member, self._clock())
            return CONFLICT
        if outcome == SUPERSEDED:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Oracle holds a later summary for login=%s "
                "conversation=%s; dropping the cached copy", login_id, conversation_id,
            )
            await self._run(self._finish, login_id, conversation_id, record["rev"], True)
            return SUPERSEDED

        cleared = await self._run(self._finish, login_id, conversation_id, record["rev"], False)
        try:
            await self._run(self._trim, login_id)
        except Exception as exc:
            logger.debug("[CONV_SUMMARY_HYBRID] Trim failed for login=%s: %s", login_id, exc)
        return PERSISTED if cleared else PERSISTED_STILL_DIRTY

    def _acquire_lock(self, login_id: str, conversation_id: str, token: str) -> bool:
        return bool(
            self._redis_factory().set(
                lock_key(login_id, conversation_id), token, nx=True, px=self.lock_ttl_ms
            )
        )

    def _release_lock(self, login_id: str, conversation_id: str, token: str) -> None:
        key = lock_key(login_id, conversation_id)
        with self._redis_factory().pipeline(transaction=True) as pipe:
            try:
                pipe.watch(key)
                if pipe.get(key) != token:
                    pipe.unwatch()
                    return
                pipe.multi()
                pipe.delete(key)
                pipe.execute()
            except WatchError:
                pass

    def _finish(
        self, login_id: str, conversation_id: str, written_rev: Optional[int], drop: bool
    ) -> bool:
        """Clear the pending mark if the cached revision is still written_rev.

        The persisted copy gets the cache TTL; drop deletes it instead.
        Returns False (stays pending) when a newer revision exists.
        """
        ikey, pkey, idx = item_key(login_id, conversation_id), pending_key(login_id), index_key(login_id)
        member = dirty_member(login_id, conversation_id)
        with self._redis_factory().pipeline(transaction=True) as pipe:
            try:
                pipe.watch(ikey, pkey)
                current = decode_record(pipe.get(ikey), login_id, conversation_id)
                if (current["rev"] if current else None) != written_rev:
                    pipe.unwatch()
                    return False
                others = [c for c in pipe.smembers(pkey) if c != conversation_id]
                pipe.multi()
                pipe.zrem(DIRTY_KEY, member)
                pipe.hdel(FAILURES_KEY, member)
                pipe.srem(pkey, conversation_id)
                if drop:
                    pipe.delete(ikey)
                    pipe.zrem(idx, conversation_id)
                    pipe.delete(loaded_key(login_id))  # next read reloads from Oracle
                elif current is not None:
                    pipe.expire(ikey, self.ttl_s)
                if not others:
                    pipe.expire(idx, self.ttl_s)
                pipe.execute()
                return True
            except WatchError:
                return False

    def _mark_failed(self, member: str) -> None:
        r = self._redis_factory()
        failures = int(r.hincrby(FAILURES_KEY, member, 1))
        delay = min(self.retry_base_s * (2 ** min(failures - 1, 10)), _RETRY_MAX_S)
        r.zadd(DIRTY_KEY, {member: self._clock() + delay}, xx=True)
        if failures >= 5:
            logger.error(
                "[CONV_SUMMARY_HYBRID] %s failed to persist %d times in a row; "
                "kept in Redis without TTL", member, failures,
            )

    def _reschedule(self, member: str, due: float) -> None:
        self._redis_factory().zadd(DIRTY_KEY, {member: due}, xx=True)

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------

    async def purge_clean(self) -> int:
        """Drop persisted cached summaries and window markers.

        Run when the hybrid store starts, so copies cached before a period
        with the flag off cannot hide newer Oracle data. Pending summaries
        are kept.
        """
        return int(await self._run(self._purge_clean))

    def _purge_clean(self) -> int:
        r = self._redis_factory()
        for key in list(r.scan_iter(match=f"{KEY_PREFIX}:loaded:*", count=500)):
            r.delete(key)
        removed = 0
        prefix = f"{KEY_PREFIX}:item:"
        for key in list(r.scan_iter(match=f"{prefix}*", count=500)):
            parts = key[len(prefix):].split(":")
            if len(parts) != 2:
                continue
            login_id, conversation_id = unquote(parts[0]), unquote(parts[1])
            pkey = pending_key(login_id)
            with r.pipeline(transaction=True) as pipe:
                try:
                    pipe.watch(key, pkey)
                    if pipe.sismember(pkey, conversation_id):
                        pipe.unwatch()
                        continue
                    pipe.multi()
                    pipe.delete(key)
                    pipe.zrem(index_key(login_id), conversation_id)
                    pipe.execute()
                    removed += 1
                except WatchError:
                    continue
        return removed

    async def invalidate(self, login_id: str, conversation_id: str) -> None:
        """After a direct Oracle write: drop the clean cached copy and the
        window marker so the next read uses Oracle. Pending copies are kept
        (the fenced writer resolves them). Raises on Redis failure."""
        await self._run(self._invalidate, login_id, conversation_id)

    def _invalidate(self, login_id: str, conversation_id: str) -> None:
        r = self._redis_factory()
        r.delete(loaded_key(login_id))
        ikey, pkey = item_key(login_id, conversation_id), pending_key(login_id)
        with r.pipeline(transaction=True) as pipe:
            try:
                pipe.watch(ikey, pkey)
                if pipe.sismember(pkey, conversation_id):
                    pipe.unwatch()
                    return
                pipe.multi()
                pipe.delete(ikey)
                pipe.zrem(index_key(login_id), conversation_id)
                pipe.execute()
            except WatchError:
                pass

    async def forget(self, login_id: str, conversation_id: str) -> None:
        """The user deleted the conversation: drop its cached and pending copies.

        Raises on Redis failure. A write to Oracle already under way is undone
        by the Oracle delete that follows (service/deletion.py).
        """
        def work() -> None:
            member = dirty_member(login_id, conversation_id)
            with self._redis_factory().pipeline(transaction=True) as pipe:
                pipe.delete(item_key(login_id, conversation_id))
                pipe.zrem(index_key(login_id), conversation_id)
                pipe.srem(pending_key(login_id), conversation_id)
                pipe.zrem(DIRTY_KEY, member)
                pipe.hdel(FAILURES_KEY, member)
                pipe.execute()

        await self._run(work)

    async def drain(self, timeout_s: Optional[float]) -> PersistReport:
        """Write pending summaries, then drop clean cached copies."""
        report = await self.flush(timeout_s)
        try:
            await self.purge_clean()
        except Exception as exc:
            logger.warning("[CONV_SUMMARY_HYBRID] Purge of cached summaries failed: %s", exc)
        return report
