"""Oracle outages: failed writes are queued in Redis and retried (oracle_retry_queue.py).

Covers the queue itself, MemoryManager's per-turn and profile writes going
through it, the recovery round (reconnect + drain), and OracleDAL.reconnect.
"""

import json
from types import SimpleNamespace

import pytest

from apex_backend.episodic_memory import oracle_retry_queue as orq
from apex_backend.episodic_memory.memory_manager import MemoryManager
from apex_backend.episodic_memory.oracle_dal import OracleDALError
from apex_backend.episodic_memory.user_summary import ProfileOracleUnavailable


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class FakeRedis:
    """The hash, sorted-set and pipeline commands the queue uses."""

    def __init__(self):
        self.hashes = {}
        self.zsets = {}
        self.down = False

    def _check(self):
        if self.down:
            raise ConnectionError("redis down")

    def hset(self, key, field, value):
        self._check()
        self.hashes.setdefault(key, {})[field] = value

    def hget(self, key, field):
        self._check()
        return self.hashes.get(key, {}).get(field)

    def hdel(self, key, field):
        self._check()
        self.hashes.get(key, {}).pop(field, None)

    def zadd(self, key, mapping):
        self._check()
        self.zsets.setdefault(key, {}).update(mapping)

    def zrem(self, key, member):
        self._check()
        self.zsets.get(key, {}).pop(member, None)

    def zcard(self, key):
        self._check()
        return len(self.zsets.get(key, {}))

    def zrangebyscore(self, key, low, high, start=0, num=None):
        self._check()
        items = sorted(
            (score, member) for member, score in self.zsets.get(key, {}).items()
            if score <= high
        )
        members = [m for _, m in items][start:]
        return members if num is None else members[:num]

    def pipeline(self, transaction=True):
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, redis):
        self.redis = redis
        self.ops = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __getattr__(self, name):
        def queue(*args, **kwargs):
            self.ops.append((name, args, kwargs))
        return queue

    def execute(self):
        self.redis._check()
        for name, args, kwargs in self.ops:
            getattr(self.redis, name)(*args, **kwargs)
        self.ops = []


def make_queue(base=30, cap=900):
    redis, clock = FakeRedis(), Clock()
    queue = orq.OracleRetryQueue(lambda: redis, retry_base_s=base, retry_max_s=cap, clock=clock)
    return queue, redis, clock


def entries(redis):
    return {k: json.loads(v) for k, v in redis.hashes.get(orq.ITEMS_KEY, {}).items()}


def due(redis):
    return redis.zsets.get(orq.DUE_KEY, {})


# ---------------------------------------------------------------------------
# The queue
# ---------------------------------------------------------------------------


async def test_entry_is_retried_after_the_base_delay_and_removed_when_done():
    queue, redis, clock = make_queue()
    seen = []

    async def handler(payload):
        seen.append(payload)
        return True

    assert await queue.add("turn", {"n": 1}) is True
    assert await queue.pending() == 1

    assert await queue.run_due({"turn": handler}) == (0, 0)  # not due yet
    clock.now += 30
    assert await queue.run_due({"turn": handler}) == (1, 0)
    assert seen == [{"n": 1}]
    assert entries(redis) == {} and due(redis) == {}


async def failing(payload):
    return False


async def test_failure_stops_the_round():
    queue, redis, clock = make_queue()
    calls = []

    async def record_and_fail(payload):
        calls.append(payload["n"])
        return False

    await queue.add("turn", {"n": 1})
    clock.now += 1
    await queue.add("turn", {"n": 2})
    clock.now += 60

    # Oracle most likely still down: the second entry is not tried.
    assert await queue.run_due({"turn": record_and_fail}) == (0, 1)
    assert calls == [1]
    first = next(k for k, v in entries(redis).items() if v["payload"]["n"] == 1)
    assert entries(redis)[first]["attempts"] == 1
    assert due(redis)[first] == clock.now + 30
    assert len(entries(redis)) == 2


async def test_failures_back_off_up_to_the_cap_and_never_drop_the_entry():
    queue, redis, clock = make_queue(base=30, cap=100)
    await queue.add("turn", {"n": 1})
    (entry_id,) = due(redis)

    delays = []
    for _ in range(5):
        clock.now = due(redis)[entry_id]
        assert await queue.run_due({"turn": failing}) == (0, 1)
        delays.append(due(redis)[entry_id] - clock.now)
    assert delays == [30, 60, 100, 100, 100]
    assert entries(redis)[entry_id]["attempts"] == 5


async def test_handler_exception_counts_as_failure_and_keeps_the_entry():
    queue, redis, clock = make_queue()

    async def boom(payload):
        raise RuntimeError("ORA-12541: no listener")

    await queue.add("turn", {"n": 1})
    clock.now += 30
    assert await queue.run_due({"turn": boom}) == (0, 1)
    assert len(entries(redis)) == 1 and len(due(redis)) == 1


async def test_entry_is_rescheduled_before_the_attempt():
    """A crash during the attempt leaves the entry queued for later."""
    queue, redis, clock = make_queue()
    await queue.add("turn", {"n": 1})
    clock.now += 30
    seen_due = []

    async def crash(payload):
        seen_due.append(dict(due(redis)))
        raise SystemExit  # not caught by the queue: stands in for a crash

    with pytest.raises(SystemExit):
        await queue.run_due({"turn": crash})
    (score,) = seen_due[0].values()
    assert score > clock.now and len(entries(redis)) == 1


async def test_unknown_kind_is_kept_and_orphan_ids_are_cleaned():
    queue, redis, clock = make_queue()
    await queue.add("mystery", {})
    redis.zadd(orq.DUE_KEY, {"orphan": 0})
    clock.now += 30

    assert await queue.run_due({}) == (0, 1)
    assert "orphan" not in due(redis)
    assert len(entries(redis)) == 1


async def test_add_reports_redis_failure():
    queue, redis, _ = make_queue()
    redis.down = True
    assert await queue.add("turn", {}) is False


async def test_batches_are_limited():
    queue, redis, clock = make_queue()
    for n in range(5):
        await queue.add("turn", {"n": n})
    clock.now += 30

    async def ok(payload):
        return True

    assert await queue.run_due({"turn": ok}, limit=2) == (2, 0)
    assert await queue.pending() == 3


# ---------------------------------------------------------------------------
# Only "Oracle unreachable" failures are retried
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("message", [
    "Oracle connection not available",
    "Batch store failed: ORA-03113: end-of-file on communication channel",
    "DPY-6005: cannot connect to database",
    "DPY-4011: the database or network closed the connection",
    "ORA-12541: TNS:no listener",
    "ORA-01034: ORACLE not available",
])
def test_unreachable_errors_are_recognised(message):
    assert orq.is_oracle_unreachable(OracleDALError(message))


@pytest.mark.parametrize("message", [
    "Batch store failed: ORA-12899: value too large for column",
    "ORA-00001: unique constraint violated",
    "ORA-00942: table or view does not exist",
    "stored 1 of 2 messages",
])
def test_rejected_writes_are_not_unreachable(message):
    assert not orq.is_oracle_unreachable(OracleDALError(message))


def test_wrapped_driver_errors_are_recognised():
    try:
        try:
            raise ConnectionResetError("socket closed")
        except ConnectionResetError as inner:
            raise OracleDALError("upsert_user_summary failed") from inner
    except OracleDALError as exc:
        assert orq.is_oracle_unreachable(exc)


async def test_a_retry_rejected_by_oracle_is_dropped_and_the_round_goes_on():
    queue, redis, clock = make_queue()
    await queue.add("turn", {"n": 1})
    clock.now += 1
    await queue.add("turn", {"n": 2})
    clock.now += 60
    seen = []

    async def handler(payload):
        seen.append(payload["n"])
        if payload["n"] == 1:
            raise OracleDALError("ORA-12899: value too large for column")
        return True

    assert await queue.run_due({"turn": handler}) == (2, 0)
    assert seen == [1, 2] and entries(redis) == {}


# ---------------------------------------------------------------------------
# MemoryManager: per-turn writes and profile updates
# ---------------------------------------------------------------------------


class FakeDAL:
    def __init__(self, configured=True, connected=True):
        self.configured = configured
        self._connected = connected
        self.rows = {}
        self.touches = []
        self.fail = False
        self.reconnects = 0
        self.reconnect_ok = True

    async def store_batch_memories(self, memories):
        if self.fail:
            raise OracleDALError("Batch store failed: ORA-03113")
        if any(m.message_id in self.rows for m in memories):
            raise OracleDALError("Batch store failed: ORA-00001: unique constraint violated")
        for m in memories:
            self.rows[m.message_id] = m
        return len(memories)

    async def touch_conversation(self, conversation_id, login_id, timestamp_ms, strict=False):
        if self.fail:
            if strict:
                raise OracleDALError("touch failed: ORA-03113: end-of-file on communication channel")
            return
        self.touches.append((conversation_id, login_id, timestamp_ms, strict))

    async def reconnect(self):
        self.reconnects += 1
        if self.reconnect_ok:
            self._connected = True
        return self._connected


OPS = [{"op": "add", "path": "profile.company", "value": "BGN"}]


class FakeProfiles:
    """unavailable: Oracle unreachable before the model call (read);
    write_unavailable: unreachable on the write, after the model call."""

    def __init__(self, hybrid=False):
        self.hybrid_enabled = hybrid
        self.calls = []
        self.applied = []
        self.fact_calls = []
        self.unavailable = False
        self.write_unavailable = False

    def _check(self, raise_on_oracle_failure, operations=None):
        if not raise_on_oracle_failure:
            return
        if self.unavailable:
            raise ProfileOracleUnavailable("Oracle not connected")
        if self.write_unavailable and operations:
            raise ProfileOracleUnavailable("profile write failed: ORA-03113", operations=operations)

    async def update_from_turn(self, login_id, human_message, ai_message,
                               raise_on_oracle_failure=False):
        self.calls.append((login_id, human_message, raise_on_oracle_failure))
        self._check(raise_on_oracle_failure, OPS)
        return True

    async def update_from_profile_facts(self, login_id, profile_facts,
                                        raise_on_oracle_failure=False):
        self.fact_calls.append((login_id, profile_facts, raise_on_oracle_failure))
        self._check(raise_on_oracle_failure, OPS)
        return True

    async def apply_operations(self, login_id, operations):
        self._check(True, operations)
        self.applied.append((login_id, operations))
        return True


def make_manager(dal=None, profiles=None):
    manager = MemoryManager.__new__(MemoryManager)
    manager.config = SimpleNamespace(
        summary_enabled=True,
        memory_gate_unanalyzed_attachments=True,
        memory_min_confidence_to_summarize=0,
        memory_trivial_turn_min_chars=12,
        oracle_retry_base_s=30,
        oracle_retry_max_s=900,
        oracle_retry_batch_size=100,
        oracle_recovery_interval_s=30,
    )
    manager._shutting_down = False
    manager.oracle_dal = dal or FakeDAL()
    manager.user_summary_service = profiles or FakeProfiles()
    queue, redis, clock = make_queue()
    manager._oracle_retry_queue = queue
    return manager, redis, clock


async def store_turn(manager, **kwargs):
    args = dict(login_id="u1", conversation_id="c1", human_message="hello there",
                ai_message="hi", model_name="m", turn_ts=1234)
    args.update(kwargs)
    await manager._store_in_oracle(**args)


async def test_turn_write_stores_both_messages_and_touches_strictly():
    manager, redis, _ = make_manager()
    await store_turn(manager)

    rows = sorted(manager.oracle_dal.rows.values(), key=lambda m: m.sequence_no)
    assert [(m.role, m.content, m.timestamp_ms) for m in rows] == [
        ("user", "hello there", 1234), ("assistant", "hi", 1234)]
    assert manager.oracle_dal.touches == [("c1", "u1", 1234, True)]
    assert entries(redis) == {}


async def test_failed_turn_write_is_queued_and_replayed_with_the_same_ids():
    manager, redis, clock = make_manager()
    manager.oracle_dal.fail = True
    await store_turn(manager)

    (entry,) = entries(redis).values()
    assert entry["kind"] == "turn"
    payload = entry["payload"]
    assert payload["turn_ts"] == 1234 and payload["human_message"] == "hello there"

    manager.oracle_dal.fail = False
    clock.now += 30
    assert await manager._run_oracle_recovery() == (1, 0)
    assert set(manager.oracle_dal.rows) == {payload["human_id"], payload["ai_id"]}
    assert manager.oracle_dal.touches == [("c1", "u1", 1234, True)]
    assert entries(redis) == {}


async def test_replay_after_a_committed_insert_counts_as_written():
    """The insert committed but the touch failed: the retry is not stuck on ORA-00001."""
    manager, redis, clock = make_manager()
    dal = manager.oracle_dal
    original_touch = dal.touch_conversation

    async def touch_fails_once(*args, **kwargs):
        dal.touch_conversation = original_touch
        raise OracleDALError("touch failed: DPY-4011: the database or network closed the connection")

    dal.touch_conversation = touch_fails_once
    await store_turn(manager)
    assert len(dal.rows) == 2 and len(entries(redis)) == 1

    clock.now += 30
    assert await manager._run_oracle_recovery() == (1, 0)
    assert len(dal.rows) == 2
    assert dal.touches == [("c1", "u1", 1234, True)]


async def test_turn_write_is_not_queued_without_oracle_or_in_temporary_chats():
    manager, redis, _ = make_manager(dal=FakeDAL(configured=False, connected=False))
    await store_turn(manager)
    assert entries(redis) == {}

    manager, redis, _ = make_manager()
    manager.oracle_dal.fail = True
    await store_turn(manager, temporary_chat=True)
    assert entries(redis) == {} and manager.oracle_dal.rows == {}


async def test_down_at_startup_is_queued_then_reconnected_and_drained():
    manager, redis, clock = make_manager(dal=FakeDAL(connected=False))
    dal = manager.oracle_dal
    await store_turn(manager)
    assert len(entries(redis)) == 1

    dal.reconnect_ok = False
    clock.now += 30
    assert await manager._run_oracle_recovery() == (0, 0)
    assert dal.reconnects == 1 and len(entries(redis)) == 1

    dal.reconnect_ok = True
    assert await manager._run_oracle_recovery() == (1, 0)
    assert len(dal.rows) == 2 and entries(redis) == {}


async def test_recovery_drains_more_than_one_batch():
    manager, redis, clock = make_manager()
    manager.config.oracle_retry_batch_size = 2
    manager.oracle_dal.fail = True
    for n in range(5):
        await store_turn(manager, conversation_id=f"c{n}")
    manager.oracle_dal.fail = False
    clock.now += 30
    assert await manager._run_oracle_recovery() == (5, 0)
    assert entries(redis) == {}


async def test_recovery_does_nothing_without_oracle_configured():
    manager, _, _ = make_manager(dal=FakeDAL(configured=False, connected=False))
    assert await manager._run_oracle_recovery() == (0, 0)
    assert manager.oracle_dal.reconnects == 0


async def test_profile_update_failing_on_oracle_is_queued_and_retried():
    profiles = FakeProfiles(hybrid=False)
    profiles.unavailable = True
    manager, redis, clock = make_manager(profiles=profiles)

    # True: handled, so the extracted-fact fallback does not write instead.
    assert await manager._update_user_summary("u1", "I work at BGN now", "ok") is True
    (entry,) = entries(redis).values()
    assert entry == {**entry, "kind": "profile_turn", "payload": {
        "login_id": "u1", "human_message": "I work at BGN now", "ai_message": "ok"}}

    clock.now += 30
    assert await manager._run_oracle_recovery() == (0, 1)  # still unavailable

    profiles.unavailable = False
    clock.now += 60
    assert await manager._run_oracle_recovery() == (1, 0)
    assert profiles.calls[-1] == ("u1", "I work at BGN now", True)
    assert entries(redis) == {}


async def test_profile_retry_is_only_used_with_the_hybrid_store_off_and_oracle_configured():
    manager, redis, _ = make_manager(profiles=FakeProfiles(hybrid=True))
    await manager._update_user_summary("u1", "I work at BGN now", "ok")
    assert manager.user_summary_service.calls[-1][2] is False

    manager, redis, _ = make_manager(
        dal=FakeDAL(configured=False, connected=False), profiles=FakeProfiles())
    await manager._update_user_summary("u1", "I work at BGN now", "ok")
    assert manager.user_summary_service.calls[-1][2] is False
    assert entries(redis) == {}


async def test_turn_write_rejected_by_oracle_is_not_queued():
    manager, redis, _ = make_manager()

    async def rejected(memories):
        raise OracleDALError("Batch store failed: ORA-12899: value too large for column")

    manager.oracle_dal.store_batch_memories = rejected
    await store_turn(manager)
    assert entries(redis) == {}


async def test_profile_write_failing_after_the_model_call_queues_the_changes():
    """Retrying applies the saved changes: the model is not called again."""
    profiles = FakeProfiles(hybrid=False)
    profiles.write_unavailable = True
    manager, redis, clock = make_manager(profiles=profiles)

    assert await manager._update_user_summary("u1", "I work at BGN now", "ok") is True
    (entry,) = entries(redis).values()
    assert (entry["kind"], entry["payload"]) == (
        "profile_ops", {"login_id": "u1", "operations": OPS})

    clock.now += 30
    assert await manager._run_oracle_recovery() == (0, 1)
    profiles.write_unavailable = False
    clock.now += 60
    assert await manager._run_oracle_recovery() == (1, 0)
    assert profiles.applied == [("u1", OPS)]
    assert len(profiles.calls) == 1  # the one model-backed update, never repeated
    assert entries(redis) == {}


async def test_queued_turn_whose_write_fails_on_retry_keeps_the_changes():
    profiles = FakeProfiles(hybrid=False)
    profiles.unavailable = True
    manager, redis, clock = make_manager(profiles=profiles)
    await manager._update_user_summary("u1", "I work at BGN now", "ok")
    assert [e["kind"] for e in entries(redis).values()] == ["profile_turn"]

    # Oracle readable again, but the write fails: the result is kept.
    profiles.unavailable, profiles.write_unavailable = False, True
    clock.now += 30
    assert await manager._run_oracle_recovery() == (1, 0)
    (entry,) = entries(redis).values()
    assert entry["kind"] == "profile_ops" and entry["payload"]["operations"] == OPS


async def test_fact_fallback_failing_on_oracle_is_queued_and_retried():
    profiles = FakeProfiles(hybrid=False)
    manager, redis, clock = make_manager(profiles=profiles)
    facts = [{"key": "company", "value": "BGN"}]
    exc = ProfileOracleUnavailable("Oracle not connected")
    await manager._queue_profile_retry("u1", exc, "profile_facts",
                                       {"login_id": "u1", "profile_facts": facts})
    (entry,) = entries(redis).values()
    assert entry["kind"] == "profile_facts"

    clock.now += 30
    assert await manager._run_oracle_recovery() == (1, 0)
    assert profiles.fact_calls == [("u1", facts, True)]


async def test_conversation_summary_copy_is_queued_and_written_with_its_id_and_time():
    manager, redis, clock = make_manager()
    manager.config.memory_semantic_dedup_enabled = False
    manager.qdrant_client = None

    class Embeddings:
        async def generate_embedding(self, text):
            return [0.0] * 8

    manager.embeddings_client = Embeddings()
    manager.oracle_dal.fail = True
    message_id = await manager._upsert_episodic_summary("u1", "c1", "Planned the Q3 launch.")

    (entry,) = entries(redis).values()
    payload = entry["payload"]
    assert entry["kind"] == "episodic_summary"
    assert (payload["message_id"], payload["content"], payload["embedding_dim"]) == (
        message_id, "Planned the Q3 launch.", 8)

    manager.oracle_dal.fail = False
    clock.now += 30
    assert await manager._run_oracle_recovery() == (1, 0)
    row = manager.oracle_dal.rows[message_id]
    assert (row.memory_type, row.timestamp_ms) == ("episodic_summary", payload["timestamp_ms"])
    assert entries(redis) == {}

    # Replaying a copy that is already there counts as written.
    await manager._retry_episodic_summary(payload)


# ---------------------------------------------------------------------------
# OracleDAL.reconnect
# ---------------------------------------------------------------------------


async def test_dal_reconnect_creates_the_pool_once(monkeypatch):
    from apex_backend.episodic_memory.repository import dal as dal_mod

    created = []

    def create_pool(**kwargs):
        created.append(kwargs)
        if len(created) == 1:
            raise RuntimeError("DPY-6005: cannot connect")
        return object()

    monkeypatch.setattr(dal_mod.oracledb, "create_pool", create_pool)
    dal = dal_mod.OracleDAL(dsn="db", user="u", password="p")
    assert dal.configured and not dal._connected

    assert await dal.reconnect() is False and not dal._connected
    assert await dal.reconnect() is True and dal._connected and dal._pool is not None
    assert await dal.reconnect() is True
    assert len(created) == 2


async def test_dal_reconnect_without_credentials_does_nothing(monkeypatch):
    from apex_backend.episodic_memory.repository import dal as dal_mod

    monkeypatch.setattr(dal_mod.oracledb, "create_pool",
                        lambda **kw: pytest.fail("must not create a pool"))
    for name in ("ORACLE_DSN", "DATABASE_URL", "ORACLE_USER", "ORACLE_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    dal = dal_mod.OracleDAL(dsn="", user="", password="")
    assert not dal.configured
    assert await dal.reconnect() is False


async def test_strict_touch_raises_when_not_connected():
    from apex_backend.episodic_memory.repository import dal as dal_mod

    dal = dal_mod.OracleDAL(dsn="db", user="u", password="p")
    await dal.touch_conversation("c1", "u1", 1)  # lenient: no error
    with pytest.raises(OracleDALError):
        await dal.touch_conversation("c1", "u1", 1, strict=True)
