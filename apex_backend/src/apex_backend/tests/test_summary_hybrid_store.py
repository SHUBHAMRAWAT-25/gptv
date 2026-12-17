"""Tests for the hybrid Redis + Oracle profile store (summary_store.py) and
its wiring into UserSummaryService, MemoryManager and the Oracle DAL.

No Redis server, database or model is used: Redis is an in-memory fake with
WATCH/MULTI semantics, Oracle is an in-memory fake with the same fencing
rules as OracleDAL.write_user_summary_fenced, and the LLM is a stub.
"""

import asyncio
import fnmatch
import json
import threading
import time
from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import WatchError

from apex_backend.episodic_memory import summary_store as ss
from apex_backend.episodic_memory import user_summary
from apex_backend.episodic_memory.summary_store import (
    DIRTY_KEY,
    FAILURES_KEY,
    HybridProfileStore,
    MutateResult,
    ProfileStoreError,
    lock_key,
    profile_key,
    revision_key,
)

LOGIN = "sandip.k"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class FakeRedis:
    """Thread-safe in-memory Redis subset with WATCH/MULTI/EXEC."""

    def __init__(self, clock):
        self.clock = clock
        self.data = {}
        self.expire_at = {}
        self.versions = {}
        self.lock = threading.RLock()
        self.down = False

    # internals
    def _check(self):
        if self.down:
            raise RedisConnectionError("Redis is down")

    def _alive(self, key):
        exp = self.expire_at.get(key)
        if exp is not None and exp <= self.clock():
            self._drop(key)

    def _touch(self, key):
        self.versions[key] = self.versions.get(key, 0) + 1

    def _drop(self, key):
        existed = key in self.data
        self.data.pop(key, None)
        self.expire_at.pop(key, None)
        if existed:
            self._touch(key)
        return existed

    def version(self, key):
        with self.lock:
            self._alive(key)
            return self.versions.get(key, 0)

    def _read(self, key, default=None):
        self._alive(key)
        return self.data.get(key, default)

    # strings
    def get(self, key):
        with self.lock:
            self._check()
            return self._read(key)

    def set(self, key, value, ex=None, px=None, nx=False, xx=False):
        with self.lock:
            self._check()
            exists = self._read(key) is not None
            if (nx and exists) or (xx and not exists):
                return None
            self.data[key] = str(value)
            self.expire_at.pop(key, None)
            if ex is not None:
                self.expire_at[key] = self.clock() + ex
            if px is not None:
                self.expire_at[key] = self.clock() + px / 1000.0
            self._touch(key)
            return True

    def delete(self, *keys):
        with self.lock:
            self._check()
            return sum(1 for key in keys if self._alive(key) or self._drop(key))

    def incr(self, key):
        with self.lock:
            self._check()
            value = int(self._read(key, "0")) + 1
            self.data[key] = str(value)
            self._touch(key)
            return value

    def expire(self, key, seconds):
        with self.lock:
            self._check()
            if self._read(key) is None:
                return False
            self.expire_at[key] = self.clock() + seconds
            self._touch(key)
            return True

    def persist(self, key):
        with self.lock:
            self._check()
            return self.expire_at.pop(key, None) is not None

    def ttl(self, key):
        with self.lock:
            if self._read(key) is None:
                return -2
            exp = self.expire_at.get(key)
            return -1 if exp is None else int(exp - self.clock())

    # sorted sets
    def zadd(self, key, mapping, nx=False, xx=False):
        with self.lock:
            self._check()
            zset = self._read(key)
            if zset is None:
                zset = {}
            added = 0
            for member, score in mapping.items():
                present = member in zset
                if (nx and present) or (xx and not present):
                    continue
                added += 0 if present else 1
                zset[member] = float(score)
            if zset:
                self.data[key] = zset
                self._touch(key)
            return added

    def zrem(self, key, *members):
        with self.lock:
            self._check()
            zset = self._read(key) or {}
            removed = sum(1 for m in members if zset.pop(m, None) is not None)
            if removed:
                if not zset:
                    self._drop(key)
                else:
                    self._touch(key)
            return removed

    def zscore(self, key, member):
        with self.lock:
            self._check()
            return (self._read(key) or {}).get(member)

    def zcard(self, key):
        with self.lock:
            self._check()
            return len(self._read(key) or {})

    def _sorted(self, key):
        return sorted((self._read(key) or {}).items(), key=lambda kv: (kv[1], kv[0]))

    def zrange(self, key, start, end):
        with self.lock:
            self._check()
            members = [m for m, _ in self._sorted(key)]
            return members[start:] if end == -1 else members[start:end + 1]

    def zrangebyscore(self, key, low, high, start=None, num=None):
        with self.lock:
            self._check()
            low = float("-inf") if low == "-inf" else float(low)
            high = float("inf") if high == "+inf" else float(high)
            members = [m for m, s in self._sorted(key) if low <= s <= high]
            if start is not None and num is not None:
                members = members[start:start + num]
            return members

    # hashes
    def hincrby(self, key, field, amount=1):
        with self.lock:
            self._check()
            h = self._read(key)
            if h is None:
                h = {}
            h[field] = int(h.get(field, 0)) + amount
            self.data[key] = h
            self._touch(key)
            return h[field]

    def hset(self, key, field, value):
        with self.lock:
            self._check()
            h = self._read(key)
            if h is None:
                h = {}
            added = 0 if field in h else 1
            h[field] = str(value)
            self.data[key] = h
            self._touch(key)
            return added

    def hget(self, key, field):
        with self.lock:
            self._check()
            value = (self._read(key) or {}).get(field)
            return None if value is None else str(value)

    def hdel(self, key, *fields):
        with self.lock:
            self._check()
            h = self._read(key) or {}
            removed = sum(1 for f in fields if h.pop(f, None) is not None)
            if removed:
                self._touch(key)
            return removed

    def scan_iter(self, match="*", count=None):
        with self.lock:
            self._check()
            keys = [k for k in list(self.data) if fnmatch.fnmatchcase(k, match)]
        for key in keys:
            yield key

    def pipeline(self, transaction=True):
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, redis):
        self._r = redis
        self.reset()

    def reset(self):
        self._watched = None
        self._queue = []
        self._immediate = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.reset()

    def watch(self, *keys):
        self._r._check()
        self._watched = {k: self._r.version(k) for k in keys}
        self._immediate = True

    def unwatch(self):
        self._watched = None
        self._immediate = False

    def multi(self):
        self._immediate = False
        self._queue = []

    def __getattr__(self, name):
        method = getattr(self._r, name)

        def call(*args, **kwargs):
            if self._immediate:
                return method(*args, **kwargs)
            self._queue.append((method, args, kwargs))
            return self

        return call

    def execute(self):
        with self._r.lock:
            self._r._check()
            if self._watched is not None:
                for key, version in self._watched.items():
                    if self._r.version(key) != version:
                        self.reset()
                        raise WatchError("Watched variable changed.")
            results = [m(*a, **kw) for m, a, kw in self._queue]
        self.reset()
        return results


class FakeOracle:
    """EM_USER_SUMMARY with the fencing rules of write_user_summary_fenced."""

    SUMMARY_WRITE_WRITTEN = "written"
    SUMMARY_WRITE_UNCHANGED = "unchanged"
    SUMMARY_WRITE_CONFLICT = "conflict"

    def __init__(self, summary=None):
        self.rows = {} if summary is None else {
            LOGIN: {"json": deepcopy(summary), "text": "", "stamp": 1}}
        self.writes = []
        self.state_reads = 0
        self.fail_reads = False
        self.fail_writes = 0
        self.before_write = None
        self.upserts = []
        self.legacy_reads = 0
        self.fact_reads = 0

    @property
    def row(self):
        return self.rows.get(LOGIN)

    def fence(self, login_id):
        row = self.rows.get(login_id)
        return None if row is None else f"stamp-{row['stamp']}"

    async def get_user_summary_state(self, login_id):
        self.state_reads += 1
        if self.fail_reads:
            raise RuntimeError("ORA-12541: no listener")
        row = self.rows.get(login_id)
        if row is None:
            return None, None
        return deepcopy(row["json"]), self.fence(login_id)

    async def get_user_summary_fence(self, login_id):
        if self.fail_reads:
            raise RuntimeError("ORA-12541: no listener")
        return self.fence(login_id)

    async def write_user_summary_fenced(self, login_id, summary, text, expected):
        if self.before_write is not None:
            hook, self.before_write = self.before_write, None
            await hook()
        if self.fail_writes:
            self.fail_writes -= 1
            raise RuntimeError("ORA-03113: end-of-file on communication channel")
        if self.fence(login_id) != expected:
            return self.SUMMARY_WRITE_CONFLICT
        row = self.rows.get(login_id)
        if row and row["json"] == summary and row["text"] == text:
            return self.SUMMARY_WRITE_UNCHANGED
        stamp = (row or {"stamp": 0})["stamp"] + 1
        self.rows[login_id] = {"json": deepcopy(summary), "text": text, "stamp": stamp}
        self.writes.append(deepcopy(summary))
        return self.SUMMARY_WRITE_WRITTEN

    # Oracle-only flow (must not be used when the hybrid store is on)
    async def get_user_summary_json(self, login_id):
        self.legacy_reads += 1
        row = self.rows.get(login_id)
        return None if row is None else deepcopy(row["json"])

    async def upsert_user_summary(self, login_id, summary_json, summary_text, strict=False):
        self.upserts.append(deepcopy(summary_json))
        row = self.rows.get(login_id)
        self.rows[login_id] = {"json": deepcopy(summary_json), "text": summary_text,
                               "stamp": (row or {"stamp": 0})["stamp"] + 1}
        return True

    async def get_persona_facts_from_summary(self, login_id):
        self.fact_reads += 1
        return [{"key": "oracle_path", "value": "used", "category": "other"}]


def make_store(summary=None, **kwargs):
    clock = Clock()
    redis = FakeRedis(clock)
    oracle = FakeOracle(summary)
    options = dict(profile_ttl_s=3600, persist_delay_s=60, retry_base_s=30,
                   lock_ttl_s=30, commit_retries=3)
    options.update(kwargs)
    store = HybridProfileStore(
        oracle_dal=oracle,
        redis_factory=lambda: redis,
        to_text=lambda s: json.dumps(s, sort_keys=True),
        clock=clock,
        **options,
    )
    return store, redis, oracle, clock


def add_skill(skill):
    def mutate(base):
        summary = deepcopy(base) if base else {"profile": {"login_id": LOGIN}}
        skills = summary.setdefault("skills", [])
        if skill in skills:
            return MutateResult(None, ss.UNCHANGED)
        skills.append(skill)
        return MutateResult(summary)
    return mutate


def cached(redis):
    raw = redis.get(profile_key(LOGIN))
    return None if raw is None else json.loads(raw)


# ---------------------------------------------------------------------------
# Reads: cache hits, misses and failures
# ---------------------------------------------------------------------------

async def test_cache_miss_reads_oracle_and_caches_a_clean_copy_with_ttl():
    store, redis, oracle, _ = make_store({"profile": {"login_id": LOGIN}, "skills": ["SQL"]})

    loaded = await store.load(LOGIN)

    assert (loaded.source, loaded.profile["skills"]) == ("oracle", ["SQL"])
    assert cached(redis)["skills"] == ["SQL"]
    assert 0 < redis.ttl(profile_key(LOGIN)) <= 3600
    assert redis.zcard(DIRTY_KEY) == 0

    again = await store.load(LOGIN)
    assert again.source == "redis" and oracle.state_reads == 1


async def test_missing_profile_is_reported_and_not_cached():
    store, redis, oracle, _ = make_store(None)

    loaded = await store.load(LOGIN)

    assert (loaded.profile, loaded.source) == (None, "missing")
    assert redis.get(profile_key(LOGIN)) is None


async def test_oracle_read_failure_is_an_error_not_a_missing_profile():
    store, redis, oracle, _ = make_store({"skills": ["SQL"]})
    oracle.fail_reads = True

    with pytest.raises(ProfileStoreError):
        await store.load(LOGIN)
    assert redis.get(profile_key(LOGIN)) is None


async def test_redis_failure_raises_unless_read_only_caller_tolerates_it():
    store, redis, oracle, _ = make_store({"skills": ["SQL"]})
    redis.down = True

    with pytest.raises(ProfileStoreError):
        await store.load(LOGIN)
    loaded = await store.load(LOGIN, tolerate_redis_error=True)
    assert (loaded.source, loaded.profile["skills"]) == ("oracle", ["SQL"])


async def test_backfill_never_replaces_a_newer_redis_copy():
    store, redis, oracle, _ = make_store({"skills": ["old"]})
    # A commit landed between the miss and the backfill.
    redis.incr(revision_key(LOGIN))
    assert store._backfill(LOGIN, {"skills": ["old"]}, None) is False
    redis.set(profile_key(LOGIN), json.dumps({"skills": ["new"]}))
    assert store._backfill(LOGIN, {"skills": ["old"]}, "1") is False
    assert cached(redis) == {"skills": ["new"]}


# ---------------------------------------------------------------------------
# Commits: dirty tracking, revisions and concurrency
# ---------------------------------------------------------------------------

async def test_commit_marks_profile_dirty_without_ttl_and_bumps_revision():
    store, redis, oracle, clock = make_store({"profile": {"login_id": LOGIN}})
    await store.load(LOGIN)  # clean copy with TTL

    result = await store.commit(LOGIN, add_skill("Python"))

    assert (result.status, result.revision) == (ss.COMMITTED, 1)
    assert cached(redis)["skills"] == ["Python"]
    assert redis.ttl(profile_key(LOGIN)) == -1
    assert redis.ttl(revision_key(LOGIN)) == -1
    assert redis.zscore(DIRTY_KEY, LOGIN) == clock.now + 60
    assert oracle.writes == []  # Oracle is written later

    clock.now += 10
    await store.commit(LOGIN, add_skill("Go"))
    # The due time is kept from the first change (bounded staleness).
    assert redis.zscore(DIRTY_KEY, LOGIN) == 1000 + 60


async def test_commit_on_cache_miss_starts_from_oracle():
    store, redis, oracle, _ = make_store({"profile": {"login_id": LOGIN}, "skills": ["SQL"]})

    result = await store.commit(LOGIN, add_skill("Python"))

    assert result.status == ss.COMMITTED
    assert cached(redis)["skills"] == ["SQL", "Python"]


async def test_commit_aborts_when_oracle_cannot_be_read():
    store, redis, oracle, _ = make_store({"skills": ["SQL"]})
    oracle.fail_reads = True

    with pytest.raises(ProfileStoreError):
        await store.commit(LOGIN, add_skill("Python"))
    assert redis.get(profile_key(LOGIN)) is None
    assert redis.zcard(DIRTY_KEY) == 0


async def test_commit_with_redis_down_writes_nothing():
    store, redis, oracle, _ = make_store({"skills": ["SQL"]})
    redis.down = True
    with pytest.raises(ProfileStoreError):
        await store.commit(LOGIN, add_skill("Python"))
    assert oracle.writes == []


async def test_rejected_or_unchanged_mutation_writes_nothing():
    store, redis, oracle, _ = make_store({"skills": ["SQL"]})
    await store.load(LOGIN)

    unchanged = await store.commit(LOGIN, add_skill("SQL"))
    rejected = await store.commit(LOGIN, lambda base: MutateResult(None, ss.REJECTED, "bad"))

    assert (unchanged.status, rejected.status, rejected.detail) == (ss.UNCHANGED, ss.REJECTED, "bad")
    assert redis.get(revision_key(LOGIN)) is None
    assert redis.zcard(DIRTY_KEY) == 0


async def test_concurrent_update_is_reapplied_to_the_newer_profile():
    store, redis, oracle, _ = make_store(None)
    await store.commit(LOGIN, add_skill("Java"))
    seen = []

    def racing(base):
        seen.append(deepcopy(base))
        if len(seen) == 1:
            # Another worker commits between this read and EXEC.
            store._commit_once(LOGIN, add_skill("Rust"), ss._UNSET, None)
        return add_skill("Python")(base)

    result = await store.commit(LOGIN, racing)

    assert result.status == ss.COMMITTED and result.attempts == 2
    assert seen[0]["skills"] == ["Java"]
    assert seen[1]["skills"] == ["Java", "Rust"]
    assert cached(redis)["skills"] == ["Java", "Rust", "Python"]
    assert redis.get(revision_key(LOGIN)) == "3"


async def test_concurrency_retries_are_bounded():
    store, redis, oracle, _ = make_store(None, commit_retries=3)
    await store.commit(LOGIN, add_skill("Java"))
    calls = []

    def always_loses(base):
        calls.append(1)
        store._commit_once(LOGIN, add_skill(f"other{len(calls)}"), ss._UNSET, None)
        return add_skill("Python")(base)

    result = await store.commit(LOGIN, always_loses)

    assert result.status == ss.RACE_LOST
    assert len(calls) == result.attempts == store.commit_retries + 1
    assert "Python" not in cached(redis)["skills"]


async def test_parallel_commits_lose_no_updates():
    store, redis, oracle, _ = make_store({"profile": {"login_id": LOGIN}}, commit_retries=200)

    def slow(skill):
        def mutate(base):
            time.sleep(0.002)  # widen the read -> EXEC window so commits overlap
            return add_skill(skill)(base)
        return mutate

    results = await asyncio.gather(*(
        store.commit(LOGIN, slow(f"skill{i}")) for i in range(20)
    ))

    assert {r.status for r in results} == {ss.COMMITTED}
    assert any(r.attempts > 2 for r in results)  # WATCH conflicts really happened
    assert sorted(cached(redis)["skills"]) == sorted(f"skill{i}" for i in range(20))
    assert redis.get(revision_key(LOGIN)) == "20"
    assert sorted(r.revision for r in results) == list(range(1, 21))


# ---------------------------------------------------------------------------
# Persistence to Oracle
# ---------------------------------------------------------------------------

async def test_due_profiles_are_persisted_then_get_a_ttl():
    store, redis, oracle, clock = make_store(None)
    await store.commit(LOGIN, add_skill("Python"))

    assert (await store.persist_due()).outcomes == {}  # not due yet
    clock.now += 61
    report = await store.persist_due()

    assert report.outcomes == {LOGIN: ss.PERSISTED}
    assert oracle.row["json"]["skills"] == ["Python"]
    assert oracle.row["text"] == json.dumps(oracle.row["json"], sort_keys=True)
    assert redis.zcard(DIRTY_KEY) == 0
    assert 0 < redis.ttl(profile_key(LOGIN)) <= 3600
    assert redis.get(lock_key(LOGIN)) is None


async def test_update_during_persist_keeps_the_profile_dirty():
    store, redis, oracle, clock = make_store(None)
    await store.commit(LOGIN, add_skill("Python"))

    async def concurrent_update():
        await store.commit(LOGIN, add_skill("Go"))

    oracle.before_write = concurrent_update
    assert await store.persist_one(LOGIN) == ss.PERSISTED_STILL_DIRTY

    assert oracle.row["json"]["skills"] == ["Python"]
    assert redis.zscore(DIRTY_KEY, LOGIN) is not None
    assert redis.ttl(profile_key(LOGIN)) == -1  # unpersisted: never expires

    assert await store.persist_one(LOGIN) == ss.PERSISTED
    assert oracle.row["json"]["skills"] == ["Python", "Go"]
    assert redis.zcard(DIRTY_KEY) == 0


async def test_oracle_write_failure_keeps_profile_dirty_and_retries_with_backoff():
    store, redis, oracle, clock = make_store(None)
    await store.commit(LOGIN, add_skill("Python"))
    oracle.fail_writes = 2

    clock.now += 61
    assert (await store.persist_due()).outcomes == {LOGIN: ss.FAILED}
    assert redis.hget(FAILURES_KEY, LOGIN) == "1"
    assert redis.zscore(DIRTY_KEY, LOGIN) == clock.now + 30
    assert redis.ttl(profile_key(LOGIN)) == -1

    assert (await store.persist_due()).outcomes == {}  # backing off
    clock.now += 31
    assert (await store.persist_due()).outcomes == {LOGIN: ss.FAILED}
    assert redis.zscore(DIRTY_KEY, LOGIN) == clock.now + 60  # doubled

    clock.now += 61
    assert (await store.persist_due()).outcomes == {LOGIN: ss.PERSISTED}
    assert redis.hget(FAILURES_KEY, LOGIN) is None
    assert oracle.row["json"]["skills"] == ["Python"]


async def test_oracle_fence_read_failure_keeps_profile_dirty():
    store, redis, oracle, clock = make_store(None)
    await store.commit(LOGIN, add_skill("Python"))
    oracle.fail_reads = True

    assert await store.persist_one(LOGIN) == ss.FAILED
    assert redis.zscore(DIRTY_KEY, LOGIN) is not None and oracle.writes == []


async def test_expired_lock_cannot_let_an_older_snapshot_overwrite_newer_data():
    store, redis, oracle, clock = make_store({"profile": {"login_id": LOGIN}, "skills": ["SQL"]})
    await store.commit(LOGIN, add_skill("Python"))  # revision 1

    async def lock_expires_while_writer_a_is_stalled():
        redis.delete(lock_key(LOGIN))                       # A's lock has expired
        await store.commit(LOGIN, add_skill("Rust"))        # revision 2
        assert await store.persist_one(LOGIN) == ss.PERSISTED  # writer B

    oracle.before_write = lock_expires_while_writer_a_is_stalled
    outcome_a = await store.persist_one(LOGIN)              # writer A, revision 1

    assert outcome_a == ss.CONFLICT
    assert len(oracle.writes) == 1
    assert oracle.row["json"]["skills"] == ["SQL", "Python", "Rust"]
    assert redis.zcard(DIRTY_KEY) == 0  # A's conflict did not re-mark it


async def test_writer_skips_a_locked_profile_and_only_releases_its_own_lock():
    store, redis, oracle, clock = make_store(None)
    await store.commit(LOGIN, add_skill("Python"))
    redis.set(lock_key(LOGIN), "other-writer", px=30000)

    assert await store.persist_one(LOGIN) == ss.LOCKED
    store._release_lock(LOGIN, "my-token")
    assert redis.get(lock_key(LOGIN)) == "other-writer"
    assert oracle.writes == []


EMPTY = {"profile": {"login_id": LOGIN}, "skills": []}


async def test_empty_profile_without_validated_withdrawals_is_rejected_at_commit():
    store, redis, oracle, clock = make_store({"profile": {"login_id": LOGIN}, "skills": ["SQL"]})
    await store.load(LOGIN)

    result = await store.commit(LOGIN, lambda base: MutateResult(deepcopy(EMPTY)))

    assert result.status == ss.REJECTED
    assert cached(redis)["skills"] == ["SQL"] and redis.zcard(DIRTY_KEY) == 0


async def test_validated_withdrawal_of_everything_is_persisted():
    store, redis, oracle, clock = make_store({"profile": {"login_id": LOGIN}, "skills": ["SQL"]})

    result = await store.commit(
        LOGIN, lambda base: MutateResult(deepcopy(EMPTY), allow_empty=True))
    assert result.status == ss.COMMITTED

    assert await store.persist_one(LOGIN) == ss.PERSISTED
    assert oracle.row["json"] == EMPTY
    assert redis.hget(ss.WITHDRAWN_KEY, LOGIN) is None and redis.zcard(DIRTY_KEY) == 0

    # Adding facts again clears the withdrawal mark.
    await store.commit(LOGIN, lambda base: MutateResult(deepcopy(EMPTY), allow_empty=True))
    await store.commit(LOGIN, add_skill("Go"))
    assert redis.hget(ss.WITHDRAWN_KEY, LOGIN) is None


async def test_empty_profile_never_overwrites_stored_data():
    store, redis, oracle, clock = make_store({"profile": {"login_id": LOGIN}, "skills": ["SQL"]})
    # An empty dirty copy that no validated withdrawal produced (e.g. a bad
    # write or a partially restored Redis).
    await store.commit(LOGIN, add_skill("Go"))
    redis.set(profile_key(LOGIN), json.dumps(EMPTY))

    assert await store.persist_one(LOGIN) == ss.REFUSED_EMPTY
    assert oracle.writes == [] and oracle.row["json"]["skills"] == ["SQL"]
    assert redis.get(profile_key(LOGIN)) is None  # next read goes to Oracle
    assert redis.zcard(DIRTY_KEY) == 0


async def test_dirty_mark_without_cached_profile_is_reported_lost():
    store, redis, oracle, clock = make_store(None)
    await store.commit(LOGIN, add_skill("Python"))
    redis.delete(profile_key(LOGIN))  # e.g. evicted by a wrong Redis policy

    assert await store.persist_one(LOGIN) == ss.LOST
    assert oracle.writes == [] and redis.zcard(DIRTY_KEY) == 0


async def test_flush_writes_everything_pending_and_reports_what_is_left():
    store, redis, oracle, clock = make_store(None)
    await store.commit(LOGIN, add_skill("Python"))
    await store.commit("other.user", add_skill("Go"))
    oracle.fail_writes = 1  # first write fails

    report = await store.flush(timeout_s=10)

    assert sorted(report.outcomes.values()) == [ss.FAILED, ss.PERSISTED]
    assert report.remaining == 1 == await store.pending_count()


async def test_purge_drops_clean_copies_but_keeps_dirty_ones():
    store, redis, oracle, clock = make_store({"profile": {"login_id": LOGIN}, "skills": ["SQL"]})
    await store.load(LOGIN)                          # clean copy
    await store.commit("other.user", add_skill("Go"))  # dirty copy

    assert await store.purge_clean() == 1
    assert redis.get(profile_key(LOGIN)) is None
    assert redis.get(profile_key("other.user")) is not None


# ---------------------------------------------------------------------------
# UserSummaryService and the feature flag
# ---------------------------------------------------------------------------

class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def __call__(self, messages, temperature, max_tokens, call_site=None):
        self.calls += 1
        return self.responses.pop(0)


@pytest.fixture
def install_llm(monkeypatch):
    def install(*responses):
        fake = FakeLLM(responses)
        import apex_backend.libs.llm as llm_pkg
        monkeypatch.setattr(llm_pkg, "chat", fake)
        return fake
    return install


def ops(*operations):
    return json.dumps({"operations": list(operations)})


DESIGNATION = {"op": "add", "path": "profile.designation", "value": "Data Engineer"}
COMPANY = {"op": "add", "path": "profile.company", "value": "BGN"}
HUMAN = "I'm a Data Engineer at BGN."


def make_service(hybrid, existing=None):
    config = SimpleNamespace(
        memory_extraction_max_chars=6000,
        summary_session_ttl_s=3600,
        summary_enabled=True,
        summary_hybrid_enabled=hybrid,
        memory_persona_max_facts=30,
    )
    store, redis, oracle, clock = make_store(existing)
    store._to_text = user_summary.summary_to_text  # as HybridProfileStore.from_config
    service = user_summary.UserSummaryService(config, oracle)
    if hybrid:
        service._hybrid_store = store

    def no_redis():
        raise AssertionError("the Oracle-only flow must not use Redis")

    service._redis = no_redis
    return service, store, redis, oracle, clock


def test_hybrid_flag_defaults_to_off(monkeypatch):
    from apex_backend.episodic_memory.config import EpisodicMemoryConfig

    monkeypatch.delenv("SUMMARY_HYBRID_ENABLED", raising=False)
    assert EpisodicMemoryConfig().summary_hybrid_enabled is False
    monkeypatch.setenv("SUMMARY_HYBRID_ENABLED", "true")
    assert EpisodicMemoryConfig().summary_hybrid_enabled is True
    # Configs without the attribute (older callers) mean "off".
    service = user_summary.UserSummaryService(SimpleNamespace(), FakeOracle())
    assert service.hybrid_enabled is False


async def test_flag_off_keeps_the_oracle_only_flow(install_llm):
    llm = install_llm(ops(DESIGNATION))
    service, store, redis, oracle, _ = make_service(hybrid=False)

    assert await service.update_from_turn(LOGIN, HUMAN, "ok") is True

    assert llm.calls == 1 and oracle.legacy_reads == 1
    assert oracle.upserts[0]["profile"]["designation"] == "Data Engineer"
    assert service._hybrid_store is None and redis.data == {}


async def test_flag_off_retry_mode_raises_when_oracle_is_unavailable(install_llm):
    """raise_on_oracle_failure: the caller queues the turn (oracle_retry_queue.py)."""
    llm = install_llm(ops(DESIGNATION))
    service, store, redis, oracle, _ = make_service(hybrid=False, existing={"profile": {}})

    oracle._connected = False
    with pytest.raises(user_summary.ProfileOracleUnavailable):
        await service.update_from_turn(LOGIN, HUMAN, "ok", raise_on_oracle_failure=True)
    assert llm.calls == 0  # no model call while Oracle is down

    oracle._connected = True

    async def failing_read(login_id):
        raise RuntimeError("ORA-12541: no listener")

    oracle.get_user_summary_json = failing_read
    with pytest.raises(user_summary.ProfileOracleUnavailable):
        await service.update_from_turn(LOGIN, HUMAN, "ok", raise_on_oracle_failure=True)
    assert llm.calls == 0 and oracle.upserts == []


def failing_upsert(error):
    async def upsert(login_id, summary_json, summary_text, strict=False):
        if strict:
            from apex_backend.episodic_memory.oracle_dal import OracleDALError
            raise OracleDALError(f"upsert_user_summary failed: {error}")
        return False
    return upsert


async def test_flag_off_retry_mode_raises_with_the_changes_when_the_write_finds_oracle_down(
        install_llm):
    install_llm(ops(DESIGNATION), ops(DESIGNATION))
    service, store, redis, oracle, _ = make_service(hybrid=False)
    oracle.upsert_user_summary = failing_upsert("ORA-03113: end-of-file on communication channel")

    with pytest.raises(user_summary.ProfileOracleUnavailable) as raised:
        await service.update_from_turn(LOGIN, HUMAN, "ok", raise_on_oracle_failure=True)
    assert raised.value.operations == [DESIGNATION]
    # Without the flag the old behaviour stands: logged, False.
    assert await service.update_from_turn(LOGIN, HUMAN, "ok") is False


async def test_flag_off_retry_mode_does_not_retry_a_write_oracle_rejected(install_llm):
    install_llm(ops(DESIGNATION))
    service, store, redis, oracle, _ = make_service(hybrid=False)
    oracle.upsert_user_summary = failing_upsert("ORA-12899: value too large for column")
    assert await service.update_from_turn(LOGIN, HUMAN, "ok", raise_on_oracle_failure=True) is False


async def test_queued_changes_apply_to_the_profile_stored_now(install_llm):
    """A retry keeps changes made in the meantime and calls no model."""
    llm = install_llm()
    service, store, redis, oracle, _ = make_service(
        hybrid=False, existing={"profile": {"company": "BGN"}})

    assert await service.apply_operations(LOGIN, [DESIGNATION]) is True
    profile = oracle.upserts[-1]["profile"]
    assert (profile["designation"], profile["company"]) == ("Data Engineer", "BGN")
    # Already applied (e.g. replayed twice): nothing to write.
    assert await service.apply_operations(LOGIN, [DESIGNATION]) is False
    assert len(oracle.upserts) == 1 and llm.calls == 0

    oracle._connected = False
    with pytest.raises(user_summary.ProfileOracleUnavailable):
        await service.apply_operations(LOGIN, [COMPANY])


async def test_flag_on_commits_to_redis_and_oracle_is_written_by_the_writer(install_llm):
    llm = install_llm(ops(DESIGNATION), ops(COMPANY))
    service, store, redis, oracle, clock = make_service(hybrid=True)

    assert await service.update_from_turn(LOGIN, HUMAN, "ok") is True
    assert await service.update_from_turn(LOGIN, HUMAN, "ok") is True

    assert llm.calls == 2 and oracle.upserts == [] and oracle.legacy_reads == 0
    profile = cached(redis)["profile"]
    assert (profile["designation"], profile["company"], profile["login_id"]) == (
        "Data Engineer", "BGN", LOGIN)
    assert redis.ttl(profile_key(LOGIN)) == -1

    clock.now += 61
    assert (await store.persist_due()).outcomes == {LOGIN: ss.PERSISTED}
    assert oracle.row["json"] == cached(redis)
    assert oracle.row["text"] == user_summary.summary_to_text(oracle.row["json"])


async def test_flag_on_storage_failures_skip_the_update_without_a_model_call(install_llm):
    llm = install_llm()
    service, store, redis, oracle, _ = make_service(hybrid=True, existing={"profile": {}})
    oracle.fail_reads = True
    assert await service.update_from_turn(LOGIN, HUMAN, "ok") is False

    oracle.fail_reads = False
    redis.down = True
    assert await service.update_from_turn(LOGIN, HUMAN, "ok") is False

    assert llm.calls == 0 and oracle.upserts == [] and oracle.writes == []


async def test_flag_on_update_racing_another_turn_keeps_both(install_llm):
    install_llm(ops(DESIGNATION))
    service, store, redis, oracle, _ = make_service(hybrid=True)
    original = store.commit

    async def commit_after_other_turn(login_id, mutate):
        other = await original(login_id, add_skill("seen-by-other-turn"))
        assert other.status == ss.COMMITTED
        return await original(login_id, mutate)

    store.commit = commit_after_other_turn
    assert await service.update_from_turn(LOGIN, HUMAN, "ok") is True

    stored = cached(redis)
    assert stored["skills"] == ["seen-by-other-turn"]
    assert stored["profile"]["designation"] == "Data Engineer"


async def test_prompt_facts_use_the_latest_unpersisted_profile(install_llm):
    install_llm(ops(DESIGNATION))
    service, store, redis, oracle, _ = make_service(hybrid=True)
    redis.set(f"persona_facts:{LOGIN}", json.dumps([{"key": "stale", "value": "x"}]))

    await service.update_from_turn(LOGIN, HUMAN, "ok")
    facts = await service.get_latest_persona_facts(LOGIN)

    assert {"key": "profile_designation", "value": "Data Engineer",
            "category": "personal_details"} in facts
    assert all(f["key"] != "stale" for f in facts)
    assert oracle.fact_reads == 0 and oracle.writes == []


async def test_flag_on_validated_withdrawal_of_all_facts_reaches_oracle(install_llm):
    existing = user_summary._empty_summary()
    existing["profile"].update({"login_id": LOGIN, "designation": "Data Engineer"})
    message = "I'm no longer a Data Engineer."
    install_llm(ops({"op": "remove", "path": "profile.designation",
                     "evidence": "I'm no longer a Data Engineer"}))
    service, store, redis, oracle, clock = make_service(hybrid=True, existing=existing)

    assert await service.update_from_turn(LOGIN, message, "ok") is True
    facts = await service.get_latest_persona_facts(LOGIN)
    assert all(f["key"] != "profile_designation" for f in facts)
    assert oracle.fact_reads == 0  # the withdrawn Oracle facts are not shown

    assert await store.persist_one(LOGIN) == ss.PERSISTED
    assert "designation" not in oracle.row["json"]["profile"]


async def test_flag_off_validated_withdrawal_of_all_facts_is_written(install_llm):
    existing = user_summary._empty_summary()
    existing["profile"].update({"login_id": LOGIN, "designation": "Data Engineer"})
    install_llm(ops({"op": "remove", "path": "profile.designation",
                     "evidence": "I'm no longer a Data Engineer"}))
    service, store, redis, oracle, _ = make_service(hybrid=False, existing=existing)

    assert await service.update_from_turn(LOGIN, "I'm no longer a Data Engineer.", "ok") is True
    assert "designation" not in oracle.upserts[0]["profile"]


async def test_prompt_facts_fall_back_to_oracle_when_storage_fails():
    service, store, redis, oracle, _ = make_service(hybrid=True, existing={"skills": ["x"]})
    redis.down = True
    oracle.fail_reads = True

    facts = await service.get_latest_persona_facts(LOGIN)

    assert facts == [{"key": "oracle_path", "value": "used", "category": "other"}]


# ---------------------------------------------------------------------------
# MemoryManager wiring
# ---------------------------------------------------------------------------

def make_manager(hybrid, drain=True):
    from apex_backend.episodic_memory.memory_manager import MemoryManager

    service, store, redis, oracle, clock = make_service(hybrid=hybrid)
    service._hybrid_store = store  # also used by the drain when the flag is off
    manager = MemoryManager.__new__(MemoryManager)
    manager.config = SimpleNamespace(
        summary_enabled=True,
        summary_hybrid_enabled=hybrid,
        summary_hybrid_drain_on_disable=drain,
        summary_hybrid_flush_timeout_s=5,
        summary_hybrid_persist_interval_s=3600,
        memory_persona_max_facts=30,
    )
    service.config = manager.config
    manager.user_summary_service = service
    manager.oracle_dal = oracle
    manager._summary_persist_task = None
    manager._shutting_down = False
    return manager, store, redis, oracle


async def test_manager_persona_facts_follow_the_flag():
    manager, store, redis, oracle = make_manager(hybrid=False)
    assert await manager.get_persona_facts(LOGIN) == [
        {"key": "oracle_path", "value": "used", "category": "other"}]
    assert redis.data == {}

    manager, store, redis, oracle = make_manager(hybrid=True)
    await store.commit(LOGIN, add_skill("Python"))
    facts = await manager.get_persona_facts(LOGIN)
    assert facts == [
        {"key": "profile_login_id", "value": LOGIN, "category": "personal_details"},
        {"key": "skills", "value": "Python", "category": "other"},
    ]
    assert oracle.fact_reads == 0
    assert await manager.get_persona_facts(LOGIN, temporary_chat=True) == []


async def test_manager_start_and_stop_with_flag_on_write_pending_profiles():
    manager, store, redis, oracle = make_manager(hybrid=True)
    await store.commit("clean.user", add_skill("x"))
    await store.persist_one("clean.user")
    assert redis.get(profile_key("clean.user")) is not None

    await manager._start_summary_hybrid()
    assert redis.get(profile_key("clean.user")) is None  # clean copy dropped
    assert manager._summary_persist_task is not None

    await store.commit(LOGIN, add_skill("Python"))  # not due yet
    manager._shutting_down = True
    await manager._stop_summary_hybrid()

    assert manager._summary_persist_task is None
    assert oracle.row["json"]["skills"] == ["Python"]
    assert redis.zcard(DIRTY_KEY) == 0


async def test_manager_with_flag_off_drains_leftover_profiles_once():
    manager, store, redis, oracle = make_manager(hybrid=True)
    await store.commit(LOGIN, add_skill("Python"))  # left pending while on

    manager, _, _, _ = make_manager(hybrid=False)
    manager.user_summary_service._hybrid_store = store
    manager.oracle_dal = oracle
    await manager._start_summary_hybrid()

    assert manager._summary_persist_task is None
    assert oracle.row["json"]["skills"] == ["Python"]
    assert redis.zcard(DIRTY_KEY) == 0 and redis.get(profile_key(LOGIN)) is None

    # Stop with the flag off does nothing to Redis.
    redis.down = True
    await manager._stop_summary_hybrid()


async def test_manager_with_flag_off_and_drain_disabled_does_not_touch_redis():
    manager, store, redis, oracle = make_manager(hybrid=False, drain=False)
    redis.down = True
    await manager._start_summary_hybrid()
    await manager._stop_summary_hybrid()
    assert manager._summary_persist_task is None


# ---------------------------------------------------------------------------
# Oracle DAL: bound SQL and fenced writes
# ---------------------------------------------------------------------------

class ScriptedCursor:
    def __init__(self, rows):
        self.rows = list(rows)
        self.executed = []
        self.rowcount = 1

    def execute(self, sql, binds=None):
        self.executed.append((" ".join(sql.split()), binds))

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None


class ScriptedPool:
    def __init__(self, cursor):
        self.cursor_obj = cursor
        self.commits = 0
        self.rollbacks = 0
        self.released = 0

    def acquire(self):
        pool = self
        return SimpleNamespace(
            cursor=lambda: pool.cursor_obj,
            commit=lambda: setattr(pool, "commits", pool.commits + 1),
            rollback=lambda: setattr(pool, "rollbacks", pool.rollbacks + 1),
        )

    def release(self, conn):
        self.released += 1


def make_dal(rows):
    from apex_backend.episodic_memory.oracle_dal import OracleDAL

    dal = OracleDAL.__new__(OracleDAL)
    cursor = ScriptedCursor(rows)
    dal._pool = ScriptedPool(cursor)
    dal._connected = True
    return dal, cursor


def summary_row(summary, stamp=datetime(2026, 1, 1, 12, 0, 0, 123456), version=1):
    return (version, json.dumps(summary), "text", stamp)


class SummaryClob:
    def __init__(self, text):
        self.text = text

    def read(self):
        return self.text


SUMMARY_REPRESENTATIONS = [
    {"profile": {"name": "Zoë", "company": "NSE"}, "skills": ["SQL", "Python"]},
    '{"skills":["SQL","Python"],"profile":{"company":"NSE","name":"Zo\\u00eb"}}',
    SummaryClob(' { "profile": { "name": "Zoë", "company": "NSE" }, "skills": ["SQL", "Python"] } '),
]


@pytest.mark.parametrize("value", SUMMARY_REPRESENTATIONS)
def test_summary_fence_normalizes_oracle_json_representations(value):
    from apex_backend.episodic_memory.oracle_dal import OracleDAL

    row = summary_row(SUMMARY_REPRESENTATIONS[0])
    assert OracleDAL._summary_fence((row[0], value, *row[2:])) == OracleDAL._summary_fence(row)


@pytest.mark.parametrize("value", SUMMARY_REPRESENTATIONS)
async def test_summary_retrieval_accepts_native_json_text_and_clob(value):
    dal, _ = make_dal([(value,)])
    assert await dal.get_user_summary_json(LOGIN) == SUMMARY_REPRESENTATIONS[0]
    row = (1, value, "text", datetime(2026, 1, 1))
    dal, _ = make_dal([row])
    profile, fence = await dal.get_user_summary_state(LOGIN)
    assert profile == SUMMARY_REPRESENTATIONS[0]
    assert fence == dal._summary_fence(row)


async def test_changed_json_still_conflicts_with_the_previous_fence():
    before = (1, {"skills": ["SQL"]}, "text", datetime(2026, 1, 1))
    after = (1, SummaryClob('{"skills":["Go"]}'), *before[2:])
    dal, cursor = make_dal([after])
    fence = dal._summary_fence(before)
    assert fence != dal._summary_fence(after)
    assert await dal.write_user_summary_fenced(LOGIN, {"skills": ["Python"]}, "t", fence) == "conflict"
    assert len(cursor.executed) == 1  # the changed profile was not overwritten


@pytest.mark.parametrize("value", SUMMARY_REPRESENTATIONS)
async def test_equivalent_summary_is_unchanged_without_a_write(value):
    row = (1, value, "text", datetime(2026, 1, 1))
    dal, cursor = make_dal([row])
    fence = dal._summary_fence((1, SUMMARY_REPRESENTATIONS[0], *row[2:]))
    assert await dal.write_user_summary_fenced(
        LOGIN, SUMMARY_REPRESENTATIONS[0], "text", fence
    ) == "unchanged"
    assert len(cursor.executed) == 1


async def test_invalid_stored_json_cannot_be_overwritten_by_fenced_write():
    dal, cursor = make_dal([(1, SummaryClob("{not json"), "text", datetime(2026, 1, 1))])
    with pytest.raises(json.JSONDecodeError):
        await dal.write_user_summary_fenced(LOGIN, {"skills": ["SQL"]}, "text", "old-fence")
    assert len(cursor.executed) == 1
    assert dal._pool.rollbacks == 1


@pytest.mark.parametrize("value", ["{not json", "", "null", "[]", SummaryClob("{not json")])
@pytest.mark.parametrize("method", ["get_user_summary_json", "get_user_summary_state", "get_user_summary_fence"])
async def test_invalid_summary_never_becomes_an_empty_profile(value, method):
    from apex_backend.episodic_memory.oracle_dal import OracleDALError

    row = (value,) if method == "get_user_summary_json" else (1, value, "text", datetime(2026, 1, 1))
    dal, _ = make_dal([row])
    with pytest.raises((json.JSONDecodeError, OracleDALError)):
        await getattr(dal, method)(LOGIN)
    assert dal._pool.rollbacks == 1


@pytest.mark.parametrize("method", ["get_user_summary_json", "get_user_summary_state", "get_user_summary_fence"])
async def test_summary_clob_read_failure_is_propagated(method):
    class UnreadableClob:
        def read(self):
            raise RuntimeError("CLOB read failed")

    value = UnreadableClob()
    row = (value,) if method == "get_user_summary_json" else (1, value, "text", datetime(2026, 1, 1))
    dal, _ = make_dal([row])
    with pytest.raises(RuntimeError, match="CLOB read failed"):
        await getattr(dal, method)(LOGIN)
    assert dal._pool.rollbacks == 1


async def test_hybrid_insert_and_subsequent_updates_persist_across_json_representations():
    # Oracle returns native JSON on SELECT, but CLOB on SELECT FOR UPDATE.
    # Exercise the real DAL with that behavior, through the Redis writer.
    class RepresentationCursor(ScriptedCursor):
        def __init__(self):
            super().__init__([])
            self.stored = None
            self.result = None
            self.writes = 0

        def execute(self, sql, binds=None):
            super().execute(sql, binds)
            if sql.strip().startswith("SELECT"):
                self.result = self.stored
                if self.stored:
                    version, data, text, stamp = self.stored
                    value = SummaryClob(json.dumps(data)) if "FOR UPDATE" in sql else deepcopy(data)
                    self.result = (version, value, text, stamp)
            else:
                self.writes += 1
                self.stored = (1, json.loads(binds["summary_json"]), binds["summary_text"],
                               datetime(2026, 1, 1, 0, 0, self.writes))

        def fetchone(self):
            return self.result

    dal, _ = make_dal([])
    cursor = RepresentationCursor()
    dal._pool = ScriptedPool(cursor)
    store, redis, _, clock = make_store()
    store.oracle_dal = dal

    for skill in ["SQL", "Python", "Go"]:
        assert (await store.commit(LOGIN, add_skill(skill))).status == ss.COMMITTED
        assert redis.zscore(DIRTY_KEY, LOGIN) is not None
        clock.now += 61
        assert (await store.persist_due()).outcomes == {LOGIN: ss.PERSISTED}
        assert cursor.stored[1] == cached(redis)
        assert redis.zscore(DIRTY_KEY, LOGIN) is None
    assert cursor.stored[1]["skills"] == ["SQL", "Python", "Go"]
    assert cursor.writes == 3
    assert sum(sql.startswith("INSERT") for sql, _ in cursor.executed) == 1
    assert sum(sql.startswith("UPDATE") for sql, _ in cursor.executed) == 2


async def test_persona_facts_query_binds_the_login_id():
    hostile = "x' OR '1'='1"
    dal, cursor = make_dal([(json.dumps({"skills": ["SQL"]}), "")])

    facts = await dal.get_persona_facts_from_summary(hostile)

    sql, binds = cursor.executed[0]
    assert hostile not in sql and ":login_id" in sql
    assert binds == {"login_id": hostile}
    assert facts == [{"key": "skills", "value": "SQL", "category": "other"}]


async def test_fenced_write_updates_only_when_the_row_is_unchanged():
    from apex_backend.episodic_memory.oracle_dal import OracleDAL

    row = summary_row({"skills": ["SQL"]})
    fence = OracleDAL._summary_fence(row)

    dal, cursor = make_dal([row])
    assert await dal.write_user_summary_fenced(LOGIN, {"skills": ["Go"]}, "t", fence) == "written"
    assert "FOR UPDATE" in cursor.executed[0][0]
    assert cursor.executed[1][0].startswith("UPDATE EM_USER_SUMMARY")
    assert cursor.executed[1][1]["login_id"] == LOGIN

    newer = summary_row({"skills": ["SQL"]}, stamp=datetime(2026, 1, 1, 12, 0, 1))
    dal, cursor = make_dal([newer])
    assert await dal.write_user_summary_fenced(LOGIN, {"skills": ["Go"]}, "t", fence) == "conflict"
    assert len(cursor.executed) == 1  # no UPDATE

    dal, cursor = make_dal([row])
    assert await dal.write_user_summary_fenced(LOGIN, {"skills": ["SQL"]}, "text", fence) == "unchanged"
    assert len(cursor.executed) == 1


async def test_fenced_write_inserts_only_when_no_row_exists():
    dal, cursor = make_dal([])
    assert await dal.write_user_summary_fenced(LOGIN, {"skills": ["Go"]}, "t", None) == "written"
    insert_sql, binds = cursor.executed[1]
    assert insert_sql.startswith("INSERT INTO EM_USER_SUMMARY") and "NOT EXISTS" in insert_sql
    assert binds["login_id"] == LOGIN

    dal, cursor = make_dal([])
    cursor.rowcount = 0  # another writer inserted first
    assert await dal.write_user_summary_fenced(LOGIN, {"skills": ["Go"]}, "t", None) == "conflict"

    dal, cursor = make_dal([])  # row vanished after the fence was read
    assert await dal.write_user_summary_fenced(LOGIN, {}, "t", "some-fence") == "conflict"


async def test_fenced_write_failure_rolls_back_and_raises():
    dal, cursor = make_dal([])

    def boom(sql, binds=None):
        raise RuntimeError("ORA-00001")

    cursor.execute = boom
    with pytest.raises(RuntimeError):
        await dal.write_user_summary_fenced(LOGIN, {}, "t", None)
    assert (dal._pool.rollbacks, dal._pool.commits, dal._pool.released) == (1, 0, 1)


async def test_summary_state_distinguishes_missing_rows_from_bad_data():
    dal, _ = make_dal([])
    assert await dal.get_user_summary_state(LOGIN) == (None, None)

    dal, _ = make_dal([summary_row({"skills": ["SQL"]})])
    data, fence = await dal.get_user_summary_state(LOGIN)
    assert data == {"skills": ["SQL"]} and fence

    dal, _ = make_dal([(1, "{not json", "", datetime(2026, 1, 1))])
    with pytest.raises(json.JSONDecodeError):
        await dal.get_user_summary_state(LOGIN)

    dal, _ = make_dal([])
    dal._connected = False
    with pytest.raises(Exception):
        await dal.get_user_summary_state(LOGIN)


async def test_extracted_fact_fallback_uses_hybrid_writer():
    service, store, redis, oracle, clock = make_service(hybrid=True)
    assert await service.update_from_profile_facts(LOGIN, [
        {"key": "full_name", "value": "Prayaas Nadge"},
    ])
    assert oracle.upserts == []
    assert cached(redis)["profile"]["name"] == "Prayaas Nadge"
    clock.now += 61
    assert (await store.persist_due()).outcomes == {LOGIN: ss.PERSISTED}
    assert oracle.row["json"]["profile"]["name"] == "Prayaas Nadge"
