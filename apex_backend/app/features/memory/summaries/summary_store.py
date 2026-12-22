"""Hybrid Redis + Oracle storage for the EM_USER_SUMMARY profile.

Off unless SUMMARY_HYBRID_ENABLED=true (config.summary_hybrid_enabled).
When off, user_summary.py reads and writes Oracle directly, exactly as before.

When on:
  * Redis holds the active profile. Reads are Redis-first; on a cache miss
    the latest Oracle row is read and cached. A missing Oracle row is not
    cached, and a failed read raises ProfileStoreError: a failure is never
    treated as "no profile", so an empty profile never replaces stored data.
  * Updates are applied with WATCH/MULTI. The caller passes a pure function
    that applies already-validated operations to the current profile; when
    another update wins the race, the function is re-applied to the newer
    profile (bounded retries, no extra model calls).
  * Every change bumps a revision and marks the profile dirty. A dirty
    profile has no TTL. Only after its revision has been written to Oracle
    does it get a TTL again.
  * A background writer persists dirty profiles to Oracle. Each write holds a
    per-profile lock and is fenced: the Oracle row must still match the
    token read before the Redis snapshot was taken, so a writer whose lock
    expired cannot overwrite newer data. The dirty mark is cleared only if
    the revision is still the one that was written. Failures keep the
    profile dirty and retry with backoff.
  * An empty profile is written to Oracle only when it is exactly the
    revision produced by validated withdrawals (MutateResult.allow_empty).
    Any other empty profile is refused, so storage failures can never
    replace stored data with an empty profile.

Redis keys (all under "summary_hybrid:", separate from the old
"user_summary:" and "persona_facts:" keys, which are not used):
  summary_hybrid:profile:<login>  profile JSON (no TTL while dirty)
  summary_hybrid:rev:<login>      revision counter (never expires)
  summary_hybrid:dirty            sorted set login -> time the write is due
  summary_hybrid:lock:<login>     writer lock token
  summary_hybrid:failures         hash login -> consecutive failed writes
  summary_hybrid:withdrawn        hash login -> revision that emptied the
                                  profile through validated withdrawals

Requirements: Redis must not evict keys without a TTL (maxmemory-policy
noeviction or volatile-*), and should have persistence (AOF) enabled, or
unpersisted profile changes can be lost. All pods must run with the same
SUMMARY_HYBRID_ENABLED value: an Oracle-only pod writing while hybrid pods
hold newer data in Redis can lose updates.

Safe rollback (turning the flag off after it was on):
  1. Keep the flag on and stop chat traffic, or let each pod shut down
     gracefully: MemoryManager.stop() writes pending profiles (bounded by
     SUMMARY_HYBRID_FLUSH_TIMEOUT_S).
  2. Check ZCARD summary_hybrid:dirty is 0. If not, start a pod with the flag
     still on and wait, or start pods with the flag off and
     SUMMARY_HYBRID_DRAIN_ON_DISABLE=true (the default): startup then writes
     what is pending and drops the clean cached copies. Read the startup log
     line "[SUMMARY_HYBRID] drain" for what is left.
  3. Deploy with SUMMARY_HYBRID_ENABLED=false on all pods together.
  Re-enabling later is safe: startup with the flag on drops clean cached
  copies first, so profiles changed by the Oracle-only flow are re-read.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from redis.exceptions import WatchError

logger = logging.getLogger(__name__)

KEY_PREFIX = "summary_hybrid"
DIRTY_KEY = f"{KEY_PREFIX}:dirty"
FAILURES_KEY = f"{KEY_PREFIX}:failures"
WITHDRAWN_KEY = f"{KEY_PREFIX}:withdrawn"
_RETRY_MAX_S = 900

# Outcomes of persist_one().
PERSISTED = "persisted"            # written (or already equal); dirty mark cleared
PERSISTED_STILL_DIRTY = "persisted_still_dirty"  # written; a newer revision arrived
LOCKED = "locked"                  # another writer holds the lock
CONFLICT = "conflict"              # Oracle changed since the fence read; retried later
FAILED = "failed"                  # Redis/Oracle error; kept dirty, retried with backoff
REFUSED_EMPTY = "refused_empty"    # empty profile not from validated withdrawals; dropped
LOST = "lost"                      # dirty mark without a profile in Redis

# Statuses of CommitResult.
COMMITTED = "committed"
UNCHANGED = "unchanged"
REJECTED = "rejected"
RACE_LOST = "race_lost"            # retries exhausted; nothing written


class ProfileStoreError(Exception):
    """Storage failed. The profile's state is unknown; do not treat it as empty."""


def profile_key(login_id: str) -> str:
    return f"{KEY_PREFIX}:profile:{login_id}"


def revision_key(login_id: str) -> str:
    return f"{KEY_PREFIX}:rev:{login_id}"


def lock_key(login_id: str) -> str:
    return f"{KEY_PREFIX}:lock:{login_id}"


def has_profile_content(summary: Any) -> bool:
    """True when the profile holds any value besides profile.login_id."""
    def walk(value: Any, path: Tuple[str, ...]) -> bool:
        if isinstance(value, dict):
            return any(walk(v, path + (str(k),)) for k, v in value.items())
        if isinstance(value, list):
            return any(walk(v, path) for v in value)
        if value in (None, "") or path == ("profile", "login_id"):
            return False
        return True

    return isinstance(summary, dict) and walk(summary, ())


@dataclass
class LoadResult:
    profile: Optional[Dict[str, Any]]
    source: str  # "redis" | "oracle" | "missing"


@dataclass
class MutateResult:
    """What the caller's mutate function returns.

    summary None means "do not write"; status then says why (UNCHANGED or
    REJECTED) and detail carries the caller's diagnostics. allow_empty
    marks a summary emptied on purpose by validated withdrawals; without
    it an empty summary is refused.
    """
    summary: Optional[Dict[str, Any]]
    status: str = COMMITTED
    detail: Any = None
    allow_empty: bool = False


@dataclass
class CommitResult:
    status: str
    revision: Optional[int] = None
    attempts: int = 0
    detail: Any = None


@dataclass
class PersistReport:
    outcomes: Dict[str, str] = field(default_factory=dict)
    remaining: Optional[int] = None

    def count(self, outcome: str) -> int:
        return sum(1 for value in self.outcomes.values() if value == outcome)


_UNSET = object()


class HybridProfileStore:
    """Redis-first profile store with fenced background writes to Oracle.

    Redis calls are synchronous redis-py calls run in a worker thread.
    """

    def __init__(
        self,
        *,
        oracle_dal: Any,
        redis_factory: Callable[[], Any],
        to_text: Callable[[Dict[str, Any]], str],
        profile_ttl_s: int = 86400,
        persist_delay_s: int = 60,
        retry_base_s: int = 30,
        lock_ttl_s: int = 30,
        commit_retries: int = 5,
        batch_size: int = 50,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.oracle_dal = oracle_dal
        self._redis_factory = redis_factory
        self._to_text = to_text
        self.profile_ttl_s = max(1, int(profile_ttl_s))
        self.persist_delay_s = max(0, int(persist_delay_s))
        self.retry_base_s = max(1, int(retry_base_s))
        self.lock_ttl_ms = max(1000, int(lock_ttl_s) * 1000)
        self.commit_retries = max(1, int(commit_retries))
        self.batch_size = max(1, int(batch_size))
        self._clock = clock

    @classmethod
    def from_config(
        cls,
        config: Any,
        *,
        oracle_dal: Any,
        redis_factory: Callable[[], Any],
        to_text: Callable[[Dict[str, Any]], str],
    ) -> "HybridProfileStore":
        def setting(name: str, default: int) -> int:
            return int(getattr(config, name, default))

        return cls(
            oracle_dal=oracle_dal,
            redis_factory=redis_factory,
            to_text=to_text,
            profile_ttl_s=setting("summary_session_ttl_s", 86400),
            persist_delay_s=setting("summary_hybrid_persist_delay_s", 15),
            retry_base_s=setting("summary_hybrid_persist_interval_s", 10),
            lock_ttl_s=setting("summary_hybrid_lock_ttl_s", 30),
            commit_retries=setting("summary_hybrid_commit_retries", 5),
            batch_size=setting("summary_hybrid_persist_batch_size", 50),
        )

    async def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(fn, *args)

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    async def load(
        self, login_id: str, *, tolerate_redis_error: bool = False
    ) -> LoadResult:
        """Latest profile: Redis first, then Oracle (cached on success).

        Raises ProfileStoreError when the profile cannot be read. With
        tolerate_redis_error, a Redis failure falls through to Oracle
        (read-only use, such as building the prompt).
        """
        redis_ok = True
        raw: Optional[str] = None
        rev: Optional[str] = None
        try:
            raw, rev = await self._run(self._read_cached, login_id)
        except Exception as exc:
            if not tolerate_redis_error:
                raise ProfileStoreError(f"Redis read failed: {exc}") from exc
            redis_ok = False
            logger.warning(
                "[SUMMARY_HYBRID] Redis read failed for login=%s; reading Oracle: %s",
                login_id, exc,
            )

        if raw is not None:
            try:
                data = json.loads(raw)
            except ValueError as exc:
                raise ProfileStoreError("Cached profile is not valid JSON") from exc
            if not isinstance(data, dict):
                raise ProfileStoreError("Cached profile is not a JSON object")
            return LoadResult(data, "redis")

        data = await self._read_oracle(login_id)
        if data is None:
            return LoadResult(None, "missing")
        if redis_ok:
            try:
                await self._run(self._backfill, login_id, data, rev)
            except Exception as exc:
                logger.debug(
                    "[SUMMARY_HYBRID] Cache backfill failed for login=%s: %s",
                    login_id, exc,
                )
        return LoadResult(data, "oracle")

    async def _read_oracle(self, login_id: str) -> Optional[Dict[str, Any]]:
        try:
            data, _fence = await self.oracle_dal.get_user_summary_state(login_id)
        except Exception as exc:
            raise ProfileStoreError(f"Oracle read failed: {exc}") from exc
        return data

    def _read_cached(self, login_id: str) -> Tuple[Optional[str], Optional[str]]:
        with self._redis_factory().pipeline(transaction=True) as pipe:
            pipe.get(profile_key(login_id))
            pipe.get(revision_key(login_id))
            raw, rev = pipe.execute()
        return raw, rev

    def _backfill(
        self, login_id: str, data: Dict[str, Any], seen_rev: Optional[str]
    ) -> bool:
        """Cache an Oracle copy unless Redis changed since seen_rev was read."""
        pkey, rkey = profile_key(login_id), revision_key(login_id)
        with self._redis_factory().pipeline(transaction=True) as pipe:
            try:
                pipe.watch(pkey, rkey)
                if pipe.get(pkey) is not None or pipe.get(rkey) != seen_rev:
                    pipe.unwatch()
                    return False
                pipe.multi()
                pipe.set(pkey, json.dumps(data, ensure_ascii=False), ex=self.profile_ttl_s)
                pipe.execute()
                return True
            except WatchError:
                return False

    # ------------------------------------------------------------------
    # Updates
    # ------------------------------------------------------------------

    async def commit(
        self,
        login_id: str,
        mutate: Callable[[Optional[Dict[str, Any]]], MutateResult],
    ) -> CommitResult:
        """Apply mutate() to the current profile atomically.

        mutate receives the current profile (None when there is none) and
        must be pure: it may run more than once. Raises ProfileStoreError on
        storage failure; nothing is written then.
        """
        oracle_base: Any = _UNSET
        seed_rev: Optional[str] = None
        attempts = 0
        # One extra round is allowed for reading Oracle on a cache miss.
        while attempts < self.commit_retries + 1:
            attempts += 1
            try:
                outcome = await self._run(
                    self._commit_once, login_id, mutate, oracle_base, seed_rev
                )
            except WatchError:
                logger.info(
                    "[SUMMARY_HYBRID] Concurrent update for login=%s; re-applying (attempt %d)",
                    login_id, attempts,
                )
                continue
            except ProfileStoreError:
                raise
            except Exception as exc:
                raise ProfileStoreError(f"Redis update failed: {exc}") from exc

            if outcome[0] == "seed":
                seed_rev = outcome[1]
                oracle_base = await self._read_oracle(login_id)
                continue
            status, revision, detail = outcome
            return CommitResult(status, revision, attempts, detail)

        logger.warning(
            "[SUMMARY_HYBRID] Gave up after %d concurrent attempts for login=%s",
            attempts, login_id,
        )
        return CommitResult(RACE_LOST, None, attempts)

    def _commit_once(
        self,
        login_id: str,
        mutate: Callable[[Optional[Dict[str, Any]]], MutateResult],
        oracle_base: Any,
        seed_rev: Optional[str],
    ) -> Tuple[Any, ...]:
        pkey, rkey = profile_key(login_id), revision_key(login_id)
        with self._redis_factory().pipeline(transaction=True) as pipe:
            pipe.watch(pkey, rkey)
            raw = pipe.get(pkey)
            current_rev = pipe.get(rkey)
            if raw is None:
                # Nothing cached: start from Oracle, but only from a read made
                # after this revision was seen (no Redis change in between).
                if oracle_base is _UNSET or seed_rev != current_rev:
                    pipe.unwatch()
                    return ("seed", current_rev)
                base = oracle_base
            else:
                try:
                    base = json.loads(raw)
                except ValueError as exc:
                    pipe.unwatch()
                    raise ProfileStoreError("Cached profile is not valid JSON") from exc
                if not isinstance(base, dict):
                    pipe.unwatch()
                    raise ProfileStoreError("Cached profile is not a JSON object")

            result = mutate(base)
            if result.summary is None:
                pipe.unwatch()
                return (result.status, None, result.detail)
            emptied = not has_profile_content(result.summary)
            if emptied and not result.allow_empty:
                pipe.unwatch()
                return (REJECTED, None, "empty profile without validated withdrawals")
            # The revision key is watched, so this is the revision INCR returns.
            new_rev = str(int(current_rev or 0) + 1)

            pipe.multi()
            pipe.set(pkey, json.dumps(result.summary, ensure_ascii=False))  # no TTL
            pipe.incr(rkey)
            pipe.persist(rkey)
            if emptied:
                pipe.hset(WITHDRAWN_KEY, login_id, new_rev)
            else:
                pipe.hdel(WITHDRAWN_KEY, login_id)
            pipe.zadd(DIRTY_KEY, {login_id: self._clock() + self.persist_delay_s}, nx=True)
            replies = pipe.execute()
        return (COMMITTED, int(replies[1]), result.detail)

    # ------------------------------------------------------------------
    # Persistence to Oracle
    # ------------------------------------------------------------------

    async def pending_count(self) -> int:
        return int(await self._run(lambda: self._redis_factory().zcard(DIRTY_KEY)))

    async def persist_due(self, limit: Optional[int] = None) -> PersistReport:
        """Write profiles whose due time has passed."""
        now = self._clock()
        logins = await self._run(
            lambda: self._redis_factory().zrangebyscore(
                DIRTY_KEY, "-inf", now, start=0, num=limit or self.batch_size
            )
        )
        return await self._persist_many(logins)

    async def flush(self, timeout_s: Optional[float] = None) -> PersistReport:
        """Write every pending profile now, until done or timeout_s passes."""
        report = PersistReport()
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        attempted: set = set()
        while True:
            logins = await self._run(
                lambda: self._redis_factory().zrange(DIRTY_KEY, 0, -1)
            )
            todo = [login for login in logins if login not in attempted]
            if not todo:
                break
            for login in todo:
                if deadline is not None and time.monotonic() >= deadline:
                    report.remaining = await self.pending_count()
                    return report
                attempted.add(login)
                report.outcomes[login] = await self._persist_safely(login)
        report.remaining = await self.pending_count()
        return report

    async def _persist_many(self, logins: List[str]) -> PersistReport:
        report = PersistReport()
        for login in logins:
            report.outcomes[login] = await self._persist_safely(login)
        return report

    async def _persist_safely(self, login_id: str) -> str:
        try:
            return await self.persist_one(login_id)
        except Exception as exc:
            logger.warning(
                "[SUMMARY_HYBRID] Persist failed for login=%s: %s", login_id, exc
            )
            try:
                await self._run(self._mark_failed, login_id)
            except Exception:
                pass
            return FAILED

    async def persist_one(self, login_id: str) -> str:
        token = uuid.uuid4().hex
        if not await self._run(self._acquire_lock, login_id, token):
            return LOCKED
        try:
            return await self._persist_locked(login_id)
        finally:
            try:
                await self._run(self._release_lock, login_id, token)
            except Exception as exc:
                logger.debug(
                    "[SUMMARY_HYBRID] Lock release failed for login=%s: %s", login_id, exc
                )

    async def _persist_locked(self, login_id: str) -> str:
        # The fence is read BEFORE the snapshot. Any snapshot newer than the
        # Oracle row is therefore paired with a fence that a later, newer
        # write invalidates.
        try:
            fence = await self.oracle_dal.get_user_summary_fence(login_id)
        except Exception as exc:
            logger.warning(
                "[SUMMARY_HYBRID] Oracle fence read failed for login=%s: %s", login_id, exc
            )
            await self._run(self._mark_failed, login_id)
            return FAILED

        raw, rev, withdrawn_rev = await self._run(self._snapshot, login_id)
        if raw is None:
            logger.error(
                "[SUMMARY_HYBRID] Dirty profile missing from Redis for login=%s; "
                "its unpersisted changes are lost (check Redis eviction/persistence)",
                login_id,
            )
            await self._run(self._finish, login_id, rev, False, False)
            return LOST

        try:
            summary = json.loads(raw)
        except ValueError:
            summary = None
        if not isinstance(summary, dict):
            logger.error(
                "[SUMMARY_HYBRID] Cached profile for login=%s is not a JSON object; "
                "not written",
                login_id,
            )
            await self._run(self._mark_failed, login_id)
            return FAILED

        if not has_profile_content(summary) and (
            withdrawn_rev is None or withdrawn_rev != rev
        ):
            # Only the exact revision produced by validated withdrawals may
            # be empty. Anything else is never written over stored data:
            # drop the Redis copy so the next read uses Oracle.
            logger.error(
                "[SUMMARY_HYBRID] Not writing an empty profile for login=%s "
                "(stored row exists: %s); dropping the cached copy",
                login_id, fence is not None,
            )
            await self._run(self._finish, login_id, rev, False, True)
            return REFUSED_EMPTY

        try:
            outcome = await self.oracle_dal.write_user_summary_fenced(
                login_id, summary, self._to_text(summary), fence
            )
        except Exception as exc:
            logger.warning(
                "[SUMMARY_HYBRID] Oracle write failed for login=%s: %s", login_id, exc
            )
            await self._run(self._mark_failed, login_id)
            return FAILED

        if outcome == getattr(self.oracle_dal, "SUMMARY_WRITE_CONFLICT", "conflict"):
            logger.info(
                "[SUMMARY_HYBRID] Oracle row changed during write for login=%s; will retry",
                login_id,
            )
            await self._run(self._reschedule, login_id, self._clock())
            return CONFLICT

        cleared = await self._run(self._finish, login_id, rev, True, False)
        return PERSISTED if cleared else PERSISTED_STILL_DIRTY

    def _snapshot(
        self, login_id: str
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """Profile, revision and withdrawal revision, read atomically."""
        with self._redis_factory().pipeline(transaction=True) as pipe:
            pipe.get(profile_key(login_id))
            pipe.get(revision_key(login_id))
            pipe.hget(WITHDRAWN_KEY, login_id)
            raw, rev, withdrawn_rev = pipe.execute()
        return raw, rev, withdrawn_rev

    def _acquire_lock(self, login_id: str, token: str) -> bool:
        return bool(
            self._redis_factory().set(lock_key(login_id), token, nx=True, px=self.lock_ttl_ms)
        )

    def _release_lock(self, login_id: str, token: str) -> None:
        """Delete the lock only if it is still ours."""
        key = lock_key(login_id)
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
        self, login_id: str, written_rev: Optional[str], expire: bool, drop: bool
    ) -> bool:
        """Clear the dirty mark if the revision is still written_rev.

        expire gives the clean profile its TTL; drop deletes it instead.
        Returns False (profile stays dirty) when a newer revision exists.
        """
        pkey, rkey = profile_key(login_id), revision_key(login_id)
        with self._redis_factory().pipeline(transaction=True) as pipe:
            try:
                pipe.watch(rkey)
                if pipe.get(rkey) != written_rev:
                    pipe.unwatch()
                    return False
                pipe.multi()
                pipe.zrem(DIRTY_KEY, login_id)
                pipe.hdel(FAILURES_KEY, login_id)
                pipe.hdel(WITHDRAWN_KEY, login_id)
                if drop:
                    pipe.delete(pkey)
                elif expire:
                    pipe.expire(pkey, self.profile_ttl_s)
                pipe.execute()
                return True
            except WatchError:
                return False

    def _mark_failed(self, login_id: str) -> None:
        r = self._redis_factory()
        failures = int(r.hincrby(FAILURES_KEY, login_id, 1))
        delay = min(self.retry_base_s * (2 ** min(failures - 1, 10)), _RETRY_MAX_S)
        # xx: only reschedule; never re-mark a profile someone else cleared.
        r.zadd(DIRTY_KEY, {login_id: self._clock() + delay}, xx=True)
        if failures >= 5:
            logger.error(
                "[SUMMARY_HYBRID] login=%s failed to persist %d times in a row; "
                "profile kept in Redis without TTL",
                login_id, failures,
            )

    def _reschedule(self, login_id: str, due: float) -> None:
        self._redis_factory().zadd(DIRTY_KEY, {login_id: due}, xx=True)

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------

    async def purge_clean(self) -> int:
        """Delete cached profiles that are not dirty (they are in Oracle).

        Run when the hybrid store starts, so copies cached before a period
        with the flag off cannot hide newer Oracle data.
        """
        return int(await self._run(self._purge_clean))

    def _purge_clean(self) -> int:
        r = self._redis_factory()
        removed = 0
        prefix = f"{KEY_PREFIX}:profile:"
        for key in list(r.scan_iter(match=f"{prefix}*", count=500)):
            login_id = key[len(prefix):]
            with r.pipeline(transaction=True) as pipe:
                try:
                    pipe.watch(key)
                    if pipe.zscore(DIRTY_KEY, login_id) is not None:
                        pipe.unwatch()
                        continue
                    pipe.multi()
                    pipe.delete(key)
                    pipe.execute()
                    removed += 1
                except WatchError:
                    continue
        return removed

    async def drain(self, timeout_s: Optional[float]) -> PersistReport:
        """Write pending profiles, then drop clean cached copies."""
        report = await self.flush(timeout_s)
        try:
            await self.purge_clean()
        except Exception as exc:
            logger.warning("[SUMMARY_HYBRID] Purge of cached profiles failed: %s", exc)
        return report
