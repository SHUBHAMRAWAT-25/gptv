"""Hybrid Redis + Oracle conversation summaries (conversation_summary_store.py).

In-memory Redis and EM_EPISODIC_SUMMARIES fakes; no server, no model calls.
Real Redis/Oracle runs are in test_conversation_summary_integration.py.
"""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from apex_backend.episodic_memory import conversation_summary_store as cs
from apex_backend.episodic_memory.conversation_summary_store import (
    DIRTY_KEY,
    HybridConversationSummaryStore,
    build_record,
    index_key,
    item_key,
    loaded_key,
    lock_key,
    pending_key,
)
from apex_backend.tests.test_summary_hybrid_store import Clock, FakeRedis

LOGIN = "alice"
OTHER = "bob"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class SetRedis(FakeRedis):
    """FakeRedis plus the commands the conversation store uses."""

    def exists(self, key):
        with self.lock:
            self._check()
            return int(self._read(key) is not None)

    def mget(self, keys):
        with self.lock:
            self._check()
            return [self._read(k) if isinstance(self._read(k), str) else None for k in keys]

    def zrevrange(self, key, start, end):
        with self.lock:
            self._check()
            members = [m for m, _ in reversed(self._sorted(key))]
            return members[start:] if end == -1 else members[start:end + 1]

    def sadd(self, key, *members):
        with self.lock:
            self._check()
            s = self._read(key)
            if s is None:
                s = set()
            added = len(set(members) - s)
            s.update(members)
            self.data[key] = s
            if added:
                self._touch(key)
            return added

    def srem(self, key, *members):
        with self.lock:
            self._check()
            s = self._read(key) or set()
            removed = len(s & set(members))
            s.difference_update(members)
            if removed:
                if s:
                    self._touch(key)
                else:
                    self._drop(key)
            return removed

    def sismember(self, key, member):
        with self.lock:
            self._check()
            return member in (self._read(key) or set())

    def smembers(self, key):
        with self.lock:
            self._check()
            return set(self._read(key) or set())

    def scard(self, key):
        with self.lock:
            self._check()
            return len(self._read(key) or set())


class FakeSummaries:
    """EM_EPISODIC_SUMMARIES with the rules of the fenced OracleDAL methods."""

    SUMMARY_WRITE_WRITTEN = "written"
    SUMMARY_WRITE_UNCHANGED = "unchanged"
    SUMMARY_WRITE_CONFLICT = "conflict"
    CONVERSATION_SUMMARY_SUPERSEDED = "superseded"

    def __init__(self):
        self.rows = {}       # (login, conv) -> row dict
        self.activity = {}   # (login, conv) -> last turn ms (EM_CONVERSATION_STATE)
        self.stamp = 0
        self.down = False
        self.reads = 0
        self.writes = 0
        self.before_write = None  # hook: runs after the fence check

    def _check(self):
        if self.down:
            raise RuntimeError("Oracle is down")

    def put(self, login, conv, summary, through, activity=None, topic=None):
        """A row written outside the store (Oracle-only path or old data)."""
        self.stamp += 1
        row = self.rows.get((login, conv))
        self.rows[(login, conv)] = {
            "summary": summary,
            "meta": {"topic": topic, "source_turn_count": 2,
                     "consolidated_through_ts_ms": through,
                     "summary_timestamp_ms": through, "model_name": "m"},
            "version": (row["version"] + 1) if row else 1,
            "updated": self.stamp,
        }
        self.activity[(login, conv)] = activity if activity is not None else through

    def _state(self, login, conv):
        row = self.rows[(login, conv)]
        meta = row["meta"]
        return {
            "conversation_id": conv,
            "summary": row["summary"],
            "topic": meta.get("topic"),
            "source_turn_count": meta.get("source_turn_count"),
            "consolidated_through_ts_ms": meta.get("consolidated_through_ts_ms"),
            "summary_timestamp_ms": meta.get("summary_timestamp_ms"),
            "model_name": meta.get("model_name"),
            "activity_ms": self.activity.get((login, conv), 0),
            "fence": self._fence(login, conv),
        }

    def _fence(self, login, conv):
        row = self.rows.get((login, conv))
        return None if row is None else f"{row['version']}|{row['updated']}"

    async def list_recent_conversation_summary_states(self, login_id, limit):
        self._check()
        self.reads += 1
        keys = [k for k in self.rows if k[0] == login_id]
        keys.sort(key=lambda k: self.activity.get(k, 0), reverse=True)
        return [self._state(*k) for k in keys[:limit]]

    async def get_conversation_summary_state(self, login_id, conversation_id):
        self._check()
        self.reads += 1
        if (login_id, conversation_id) not in self.rows:
            return None
        return self._state(login_id, conversation_id)

    async def get_conversation_summary_fence(self, login_id, conversation_id):
        self._check()
        return self._fence(login_id, conversation_id)

    async def write_conversation_summary_fenced(self, login_id, conversation_id, record, expected_fence):
        self._check()
        if self._fence(login_id, conversation_id) != expected_fence:
            return self.SUMMARY_WRITE_CONFLICT
        if self.before_write:
            hook, self.before_write = self.before_write, None
            hook()
            if self._fence(login_id, conversation_id) != expected_fence:
                return self.SUMMARY_WRITE_CONFLICT
        row = self.rows.get((login_id, conversation_id))
        meta = {k: record.get(k) for k in (
            "topic", "source_turn_count", "consolidated_through_ts_ms",
            "summary_timestamp_ms", "model_name")}
        if row is not None:
            if row["meta"]["consolidated_through_ts_ms"] > meta["consolidated_through_ts_ms"]:
                return self.CONVERSATION_SUMMARY_SUPERSEDED
            if row["meta"] == meta and row["summary"] == record["summary"]:
                return self.SUMMARY_WRITE_UNCHANGED
        self.stamp += 1
        self.writes += 1
        self.rows[(login_id, conversation_id)] = {
            "summary": record["summary"], "meta": meta,
            "version": (row["version"] + 1) if row else 1, "updated": self.stamp,
        }
        self.activity.setdefault((login_id, conversation_id), meta["consolidated_through_ts_ms"])
        return self.SUMMARY_WRITE_WRITTEN

    async def upsert_conversation_summary(self, login_id, conversation_id, summary_content,
                                          topic, source_turn_count, consolidated_through_ts_ms,
                                          summary_timestamp_ms, model_name=None):
        self._check()
        self.put(login_id, conversation_id, summary_content, consolidated_through_ts_ms, topic=topic)
        return True


def make_store(window=20, ttl=86400, delay=15, redis=None, oracle=None, clock=None):
    clock = clock or Clock()
    redis = redis or SetRedis(clock)
    oracle = oracle or FakeSummaries()
    store = HybridConversationSummaryStore(
        oracle_dal=oracle, redis_factory=lambda: redis, window_size=window, ttl_s=ttl,
        persist_delay_s=delay, retry_base_s=10, lock_ttl_s=30, commit_retries=5, clock=clock,
    )
    return store, redis, oracle, clock


def rec(conv, summary, through, login=LOGIN, topic=None):
    return build_record(login, conv, summary, topic, 2, through, through, "memory-consolidation")


def ids(window):
    return [s["conversation_id"] for s in window.summaries]


# ---------------------------------------------------------------------------
# Login-time loading, cache hits and misses
# ---------------------------------------------------------------------------

async def test_first_read_loads_latest_window_from_oracle_by_activity():
    store, redis, oracle, clock = make_store(window=20)
    for i in range(25):
        oracle.put(LOGIN, f"c{i:02d}", f"summary {i}", through=1000 + i, activity=5000 + i)

    window = await store.warm(LOGIN)

    assert window.source == "oracle"
    assert ids(window) == [f"c{i:02d}" for i in range(24, 4, -1)]  # latest 20
    assert redis.exists(loaded_key(LOGIN))
    assert redis.zcard(index_key(LOGIN)) == 20
    assert 0 < redis.ttl(item_key(LOGIN, "c24")) <= 86400  # persisted copies expire
    assert redis.zcard(DIRTY_KEY) == 0                      # nothing to write back


async def test_valid_cached_window_is_reused_without_oracle():
    store, redis, oracle, clock = make_store()
    oracle.put(LOGIN, "c1", "first", 100)
    await store.get_window(LOGIN)
    reads = oracle.reads

    window = await store.get_window(LOGIN)

    assert window.source == "redis" and ids(window) == ["c1"]
    assert oracle.reads == reads


async def test_expired_or_missing_items_reload_from_oracle():
    store, redis, oracle, clock = make_store(ttl=100)
    oracle.put(LOGIN, "c1", "first", 100)
    await store.get_window(LOGIN)

    clock.now += 101  # TTL passed: items and marker gone
    window = await store.get_window(LOGIN)
    assert window.source == "oracle" and ids(window) == ["c1"]

    redis.delete(item_key(LOGIN, "c1"))  # incomplete window
    window = await store.get_window(LOGIN)
    assert window.source == "oracle" and ids(window) == ["c1"]


async def test_oracle_never_overwrites_unpersisted_or_later_redis_copies():
    store, redis, oracle, clock = make_store()
    oracle.put(LOGIN, "c1", "old oracle", 100)
    oracle.put(LOGIN, "c2", "old oracle", 100)
    await store.commit(LOGIN, "c1", rec("c1", "pending newer", 200))   # unpersisted
    await store.commit(LOGIN, "c2", rec("c2", "newer, persisted", 200))
    clock.now += 20
    await store.persist_one(LOGIN, "c2")
    oracle.put(LOGIN, "c2", "older again", 150)  # an older copy reaches Oracle

    redis.delete(loaded_key(LOGIN))
    window = await store.get_window(LOGIN)

    by_id = {s["conversation_id"]: s["summary"] for s in window.summaries}
    assert by_id == {"c1": "pending newer", "c2": "newer, persisted"}


async def test_current_conversation_cache_miss_reads_oracle_once():
    store, redis, oracle, clock = make_store()
    oracle.put(LOGIN, "c9", "old conversation", 50)

    first = await store.get_summary(LOGIN, "c9")
    reads = oracle.reads
    second = await store.get_summary(LOGIN, "c9")

    assert first["summary"] == second["summary"] == "old conversation"
    assert oracle.reads == reads
    assert await store.get_summary(LOGIN, "missing") is None


# ---------------------------------------------------------------------------
# New summaries, updates and persistence
# ---------------------------------------------------------------------------

async def test_new_summary_is_in_redis_first_then_persisted_after_delay():
    store, redis, oracle, clock = make_store(delay=15)

    result = await store.commit(LOGIN, "c1", rec("c1", "talked about Oracle", 100))

    assert result.status == cs.COMMITTED
    assert redis.ttl(item_key(LOGIN, "c1")) == -1          # no TTL while unpersisted
    assert redis.sismember(pending_key(LOGIN), "c1")
    assert (LOGIN, "c1") not in oracle.rows
    assert (await store.persist_due()).outcomes == {}       # not due yet

    clock.now += 15
    report = await store.persist_due()

    assert list(report.outcomes.values()) == [cs.PERSISTED]
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "talked about Oracle"
    assert redis.zcard(DIRTY_KEY) == 0 and not redis.sismember(pending_key(LOGIN), "c1")
    assert 0 < redis.ttl(item_key(LOGIN, "c1")) <= 86400


async def test_existing_summary_update_bumps_oracle_version():
    store, redis, oracle, clock = make_store(delay=0)
    oracle.put(LOGIN, "c1", "first version", 100)
    await store.get_window(LOGIN)

    await store.commit(LOGIN, "c1", rec("c1", "second version", 200))
    await store.persist_due()

    row = oracle.rows[(LOGIN, "c1")]
    assert row["summary"] == "second version" and row["version"] == 2
    assert row["meta"]["consolidated_through_ts_ms"] == 200


async def test_same_or_older_summary_is_not_written_again():
    store, redis, oracle, clock = make_store(delay=0)
    first = await store.commit(LOGIN, "c1", rec("c1", "summary", 200))
    same = await store.commit(LOGIN, "c1", rec("c1", "summary", 200))
    older = await store.commit(LOGIN, "c1", rec("c1", "older summary", 100))

    assert (same.status, same.revision) == (cs.UNCHANGED, first.revision)
    assert (older.status, older.revision) == (cs.STALE, first.revision)
    assert json.loads(redis.get(item_key(LOGIN, "c1")))["summary"] == "summary"


async def test_oracle_failure_keeps_summary_pending_and_retries():
    store, redis, oracle, clock = make_store(delay=0)
    await store.commit(LOGIN, "c1", rec("c1", "keep me", 100))
    oracle.down = True

    assert list((await store.persist_due()).outcomes.values()) == [cs.FAILED]
    assert redis.ttl(item_key(LOGIN, "c1")) == -1
    assert (await store.persist_due()).outcomes == {}  # backing off

    oracle.down = False
    clock.now += 10
    assert list((await store.persist_due()).outcomes.values()) == [cs.PERSISTED]
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "keep me"


async def test_fenced_write_retries_when_oracle_changes_mid_write():
    store, redis, oracle, clock = make_store(delay=0)
    oracle.put(LOGIN, "c1", "stored", 100)
    await store.commit(LOGIN, "c1", rec("c1", "from redis", 200))
    oracle.before_write = lambda: oracle.put(LOGIN, "c1", "racing writer", 150)

    assert await store.persist_one(LOGIN, "c1") == cs.CONFLICT
    assert redis.zscore(DIRTY_KEY, cs.dirty_member(LOGIN, "c1")) is not None
    assert await store.persist_one(LOGIN, "c1") == cs.PERSISTED
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "from redis"


async def test_later_oracle_summary_supersedes_cached_copy():
    store, redis, oracle, clock = make_store(delay=0)
    await store.commit(LOGIN, "c1", rec("c1", "older", 100))
    oracle.put(LOGIN, "c1", "newer, written directly", 300)

    assert await store.persist_one(LOGIN, "c1") == cs.SUPERSEDED
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "newer, written directly"
    assert redis.get(item_key(LOGIN, "c1")) is None
    window = await store.get_window(LOGIN)
    assert window.summaries[0]["summary"] == "newer, written directly"


async def test_lock_and_lost_entries():
    store, redis, oracle, clock = make_store(delay=0)
    await store.commit(LOGIN, "c1", rec("c1", "x", 100))
    redis.set(lock_key(LOGIN, "c1"), "other-writer", px=30000)
    assert await store.persist_one(LOGIN, "c1") == cs.LOCKED

    redis.delete(lock_key(LOGIN, "c1"), item_key(LOGIN, "c1"))  # evicted
    assert await store.persist_one(LOGIN, "c1") == cs.LOST
    assert redis.zcard(DIRTY_KEY) == 0


# ---------------------------------------------------------------------------
# Rolling window
# ---------------------------------------------------------------------------

async def test_rolling_window_trims_only_persisted_summaries():
    store, redis, oracle, clock = make_store(window=3, delay=0)
    for i in range(5):
        await store.commit(LOGIN, f"c{i}", rec(f"c{i}", f"summary {i}", 100 + i))

    assert redis.zcard(index_key(LOGIN)) == 5          # all unpersisted: none trimmed
    clock.now += 100000                                 # far past any TTL
    assert all(redis.get(item_key(LOGIN, f"c{i}")) for i in range(5))

    await store.flush()

    assert all(oracle.rows[(LOGIN, f"c{i}")] for i in range(5))
    assert redis.zrevrange(index_key(LOGIN), 0, -1) == ["c4", "c3", "c2"]
    assert redis.get(item_key(LOGIN, "c0")) is None
    assert ids(await store.get_window(LOGIN)) == ["c4", "c3", "c2"]


async def test_window_orders_by_conversation_activity():
    store, redis, oracle, clock = make_store(delay=0)
    oracle.put(LOGIN, "old-but-active", "a", through=100, activity=900)
    oracle.put(LOGIN, "recent-summary", "b", through=500, activity=600)
    assert ids(await store.get_window(LOGIN)) == ["old-but-active", "recent-summary"]


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------

async def test_concurrent_updates_keep_the_latest_summary():
    store, redis, oracle, clock = make_store(delay=0)
    results = await asyncio.gather(*[
        store.commit(LOGIN, "c1", rec("c1", f"version {t}", t)) for t in (300, 100, 200, 250)
    ])
    assert all(r.status in (cs.COMMITTED, cs.STALE, cs.RACE_LOST) for r in results)
    cached = json.loads(redis.get(item_key(LOGIN, "c1")))
    assert cached["summary"] == "version 300"

    await asyncio.gather(*[
        store.commit(LOGIN, f"p{i}", rec(f"p{i}", f"parallel {i}", 400 + i)) for i in range(8)
    ])
    assert redis.zcard(index_key(LOGIN)) == 9
    await asyncio.gather(store.flush(), store.flush())
    assert all(oracle.rows[(LOGIN, f"p{i}")] for i in range(8))
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "version 300"


async def test_update_during_persist_stays_pending():
    store, redis, oracle, clock = make_store(delay=0)
    await store.commit(LOGIN, "c1", rec("c1", "first", 100))

    def update_now():  # a newer summary arrives while the first is being written
        store._commit_once(LOGIN, "c1", rec("c1", "second", 200))

    oracle.before_write = update_now
    assert await store.persist_one(LOGIN, "c1") == cs.PERSISTED_STILL_DIRTY
    assert redis.ttl(item_key(LOGIN, "c1")) == -1
    assert await store.persist_one(LOGIN, "c1") == cs.PERSISTED
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "second"


# ---------------------------------------------------------------------------
# Restart, storage failures, isolation
# ---------------------------------------------------------------------------

async def test_restart_keeps_pending_and_drops_clean_copies():
    store, redis, oracle, clock = make_store(delay=0)
    oracle.put(LOGIN, "clean", "stored", 100)
    await store.get_window(LOGIN)
    await store.commit(LOGIN, "pending", rec("pending", "not yet in oracle", 200))

    restarted, _, _, _ = make_store(redis=redis, oracle=oracle, clock=clock)
    assert await restarted.purge_clean() == 1
    assert redis.get(item_key(LOGIN, "clean")) is None
    assert not redis.exists(loaded_key(LOGIN))

    report = await restarted.flush(5)
    assert report.remaining == 0
    assert oracle.rows[(LOGIN, "pending")]["summary"] == "not yet in oracle"
    assert ids(await restarted.get_window(LOGIN)) == ["pending", "clean"]


async def test_redis_failure_reads_oracle_and_rejects_writes():
    store, redis, oracle, clock = make_store()
    oracle.put(LOGIN, "c1", "stored", 100)
    redis.down = True

    window = await store.get_window(LOGIN)
    assert window.source == "oracle" and ids(window) == ["c1"]
    assert (await store.get_summary(LOGIN, "c1"))["summary"] == "stored"
    with pytest.raises(cs.ConversationSummaryStoreError):
        await store.commit(LOGIN, "c2", rec("c2", "x", 100))


async def test_oracle_failure_on_load_uses_cached_summaries():
    store, redis, oracle, clock = make_store(delay=0)
    await store.commit(LOGIN, "c1", rec("c1", "cached", 100))
    oracle.down = True

    window = await store.get_window(LOGIN)
    assert window.source == "redis_partial" and ids(window) == ["c1"]

    redis.down = True
    assert (await store.get_window(LOGIN)).summaries == []


async def test_users_are_isolated():
    store, redis, oracle, clock = make_store(delay=0)
    oracle.put(OTHER, "shared-id", "bob's summary", 100)
    await store.commit(LOGIN, "shared-id", rec("shared-id", "alice's summary", 100))
    await store.commit(LOGIN, "x:y", rec("x:y", "colon ids", 100))
    await store.commit("alice:x", "y", rec("y", "other login", 100, login="alice:x"))

    assert [s["summary"] for s in (await store.get_window(OTHER)).summaries] == ["bob's summary"]
    alice = {s["conversation_id"]: s["summary"] for s in (await store.get_window(LOGIN)).summaries}
    assert alice == {"shared-id": "alice's summary", "x:y": "colon ids"}

    # A record stored under another user's key is ignored.
    redis.set(item_key(OTHER, "planted"), json.dumps(rec("planted", "alice data", 100)))
    redis.zadd(index_key(OTHER), {"planted": 1})
    assert await store.get_summary(OTHER, "planted") is None
    with pytest.raises(ValueError):
        await store.commit(OTHER, "c1", rec("c1", "wrong owner", 100))


# ---------------------------------------------------------------------------
# MemoryManager wiring
# ---------------------------------------------------------------------------

def make_manager(enabled=True, max_chars=12000, window=20):
    from apex_backend.episodic_memory.memory_manager import MemoryManager

    store, redis, oracle, clock = make_store(window=window, delay=0)
    manager = MemoryManager.__new__(MemoryManager)
    manager.config = SimpleNamespace(
        conversation_summary_hybrid_enabled=enabled,
        conversation_summary_context_max_chars=max_chars,
        summary_hybrid_drain_on_disable=True,
        summary_hybrid_flush_timeout_s=5,
        conversation_summary_hybrid_persist_interval_s=3600,
        memory_recent_summary_limit=3,
    )
    manager.oracle_dal = oracle
    manager._conversation_summary_store = store
    manager._conv_summary_persist_task = None
    manager._shutting_down = False

    async def get_persona_facts(login_id, temporary_chat=False):
        return []

    manager.get_persona_facts = get_persona_facts
    return manager, store, redis, oracle


async def test_context_has_the_current_summary_but_never_earlier_ones():
    """Earlier conversations need the user's consent (past_context.py)."""
    manager, store, redis, oracle = make_manager()
    oracle.put(LOGIN, "current", "We are designing the Redis cache.", 500)
    oracle.put(LOGIN, "budget", "Discussed the quarterly budget forecast.", 100)

    context = await manager.build_memory_context(
        LOGIN, "update the budget forecast", exclude_conversation_id="current")

    assert context == "Summary of this conversation so far:\nWe are designing the Redis cache."
    assert await manager.build_memory_context(LOGIN, "update the budget forecast") is None


async def test_past_candidates_share_words_with_the_query_best_first():
    manager, store, redis, oracle = make_manager()
    oracle.put(LOGIN, "current", "We are designing the budget cache.", 500)
    oracle.put(LOGIN, "budget", "Discussed the quarterly budget forecast.", 100)
    oracle.put(LOGIN, "partial", "Budget meeting moved.", 300)
    oracle.put(LOGIN, "lunch", "Talked about lunch plans.", 400)
    oracle.put(LOGIN, "refused", "The budget forecast for Q3.", 200)

    candidates = await manager.find_past_summary_candidates(
        LOGIN, "update the budget forecast", "current", exclude_ids=["refused"])

    # Not the current conversation, nothing without shared words, nothing refused.
    assert [c["conversation_id"] for c in candidates] == ["budget", "partial"]
    assert candidates[0]["keyword_score"] > candidates[1]["keyword_score"]


async def test_past_candidates_respect_the_score_floor_and_limit():
    manager, store, redis, oracle = make_manager()
    for i in range(8):
        oracle.put(LOGIN, f"c{i}", f"kafka consumer lag notes {i}", 100 + i)
    oracle.put(LOGIN, "weak", "kafka", 50)

    query = "kafka consumer lag fix again today please"  # 5 words count; c*: 3/5, weak: 1/5

    async def ids():
        return [c["conversation_id"] for c in
                await manager.find_past_summary_candidates(LOGIN, query, None)]

    manager.config.past_context_max_candidates = 3
    assert await ids() == ["c7", "c6", "c5"]  # same score: newest first

    manager.config.past_context_max_candidates = 20
    assert (await ids())[-1] == "weak" and len(await ids()) == 9

    manager.config.past_context_min_keyword_score = 0.5
    assert "weak" not in await ids() and len(await ids()) == 8


async def test_agreed_summaries_load_by_id_redis_first():
    manager, store, redis, oracle = make_manager()
    oracle.put(LOGIN, "a", "summary a", 100)
    oracle.put(LOGIN, "b", "summary b", 200)
    oracle.put(OTHER, "x", "bob's summary", 300)

    loaded = await manager.load_conversation_summaries(LOGIN, ["b", "a", "missing", "x"])
    assert [r["summary"] for r in loaded] == ["summary b", "summary a"]  # never Bob's
    reads = oracle.reads
    assert [r["summary"] for r in await manager.load_conversation_summaries(LOGIN, ["a"])] == ["summary a"]
    assert oracle.reads == reads  # now cached in Redis


async def test_context_needs_a_verified_identity():
    manager, store, redis, oracle = make_manager()
    oracle.put(LOGIN, "c1", "private summary", 100)
    assert await manager.build_memory_context(LOGIN, "q", include_profile=False) is None
    assert oracle.reads == 0


async def test_consolidation_writes_redis_first_and_falls_back_to_oracle():
    manager, store, redis, oracle = make_manager()
    fields = dict(login_id=LOGIN, conversation_id="c1", summary_content="new summary",
                  topic="t", source_turn_count=4, consolidated_through_ts_ms=100,
                  summary_timestamp_ms=101, model_name="memory-consolidation")

    assert await manager._save_conversation_summary(**fields) is True
    assert (LOGIN, "c1") not in oracle.rows
    assert json.loads(redis.get(item_key(LOGIN, "c1")))["summary"] == "new summary"

    redis.down = True
    fields.update(conversation_id="c2", summary_content="written directly")
    assert await manager._save_conversation_summary(**fields) is True
    assert oracle.rows[(LOGIN, "c2")]["summary"] == "written directly"


async def test_flag_off_keeps_the_oracle_only_paths():
    manager, store, redis, oracle = make_manager(enabled=False)
    calls = []

    async def list_candidates(**kwargs):
        calls.append(kwargs)
        return [{"conversation_id": "old", "summary": "from oracle", "topic": "", "timestamp_ms": 1}]

    oracle.list_conversation_summary_candidates = list_candidates
    # The prompt never carries earlier summaries; they are only consent candidates.
    assert await manager.build_memory_context(LOGIN, "q", exclude_conversation_id="c") is None
    assert calls == []
    candidates = await manager.find_past_summary_candidates(LOGIN, "notes from oracle", "c")
    assert [c["summary"] for c in candidates] == ["from oracle"]
    assert calls[0]["limit"] == 3 and calls[0]["exclude_conversation_id"] == "c"

    assert await manager._save_conversation_summary(
        login_id=LOGIN, conversation_id="c1", summary_content="direct", topic=None,
        source_turn_count=1, consolidated_through_ts_ms=1, summary_timestamp_ms=1) is True
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "direct"
    assert redis.data == {}


async def test_manager_start_and_stop_persist_pending_summaries():
    manager, store, redis, oracle = make_manager()
    oracle.put(LOGIN, "clean", "stored", 100)
    await store.get_window(LOGIN)
    await store.commit(LOGIN, "c1", rec("c1", "pending at shutdown", 200))

    await manager._start_conversation_summary_hybrid()
    assert manager._conv_summary_persist_task is not None
    assert redis.get(item_key(LOGIN, "clean")) is None

    manager._shutting_down = True
    await manager._stop_conversation_summary_hybrid()
    assert manager._conv_summary_persist_task is None
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "pending at shutdown"
    assert redis.zcard(DIRTY_KEY) == 0


async def test_flag_off_startup_drains_leftover_summaries():
    manager, store, redis, oracle = make_manager(enabled=True)
    await store.commit(LOGIN, "c1", rec("c1", "left pending", 100))
    manager.config.conversation_summary_hybrid_enabled = False

    await manager._start_conversation_summary_hybrid()

    assert manager._conv_summary_persist_task is None
    assert oracle.rows[(LOGIN, "c1")]["summary"] == "left pending"
    assert redis.zcard(DIRTY_KEY) == 0
