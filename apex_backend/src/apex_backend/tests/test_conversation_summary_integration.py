"""Conversation-summary hybrid store against a real Redis and Oracle.

Opt-in: set APEX_INTEGRATION=1 (and APEX_ENV_FILE when the env file is not
found by default). Uses a unique throwaway login; its EM_EPISODIC_SUMMARIES
and EM_CONVERSATION_STATE rows and Redis keys are deleted afterwards.
"""

import asyncio
import os
import uuid

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("APEX_INTEGRATION") != "1",
                       reason="set APEX_INTEGRATION=1 to run against real Redis/Oracle"),
]


@pytest.fixture
async def env():
    from apex_backend.config.env_bootstrap import load_monorepo_env
    load_monorepo_env()
    from apex_backend.infrastructure import redis_store
    from apex_backend.episodic_memory.config import EpisodicMemoryConfig
    from apex_backend.episodic_memory.conversation_summary_store import (
        KEY_PREFIX, HybridConversationSummaryStore, dirty_member, _q,
    )
    from apex_backend.episodic_memory.oracle_dal import OracleDAL

    config = EpisodicMemoryConfig.from_env()
    dal = OracleDAL(dsn=config.oracle_dsn, user=config.oracle_user,
                    password=config.oracle_password, pool_size=4,
                    min_connections=1, max_connections=4)
    await dal.start()
    redis = redis_store.get_redis()
    redis.ping()
    login, other = f"itest-conv-{uuid.uuid4().hex[:10]}", f"itest-other-{uuid.uuid4().hex[:10]}"

    def make_store(window=2):
        return HybridConversationSummaryStore(
            oracle_dal=dal, redis_factory=lambda: redis, window_size=window,
            ttl_s=300, persist_delay_s=0, retry_base_s=1, lock_ttl_s=30)

    yield dal, redis, make_store, login, other

    def cleanup(cursor):
        for user in (login, other):
            cursor.execute("DELETE FROM EM_EPISODIC_SUMMARIES WHERE LOGIN_ID = :l", {"l": user})
            cursor.execute(f"DELETE FROM {dal.CONVERSATION_STATE_TABLE} WHERE LOGIN_ID = :l", {"l": user})
    await asyncio.to_thread(dal._run_summary_tx, cleanup)
    for user in (login, other):
        for key in list(redis.scan_iter(match=f"{KEY_PREFIX}:*{_q(user)}*", count=500)):
            redis.delete(key)
        for member in redis.zrange(f"{KEY_PREFIX}:dirty", 0, -1):
            if user in member:
                redis.zrem(f"{KEY_PREFIX}:dirty", member)
                redis.hdel(f"{KEY_PREFIX}:failures", member)
    await dal.stop()


async def seed(dal, login, conv, text, through, activity):
    await dal.upsert_conversation_summary(
        login_id=login, conversation_id=conv, summary_content=text, topic="t",
        source_turn_count=2, consolidated_through_ts_ms=through,
        summary_timestamp_ms=through, model_name="itest")
    await dal.touch_conversation(conv, login, activity)
    await dal.mark_conversation_consolidated(conv, activity)  # keep it out of the live sweep


async def test_real_redis_and_oracle_round_trip(env):
    from apex_backend.episodic_memory import conversation_summary_store as cs

    dal, redis, make_store, login, other = env
    await seed(dal, login, "a", "summary a", 100, 1000)
    await seed(dal, login, "b", "summary b", 200, 3000)
    await seed(dal, login, "c", "summary c", 300, 2000)
    await seed(dal, other, "b", "other user's b", 100, 9000)
    store = make_store(window=2)

    # Login-time load from Oracle (by activity), then a pure cache hit.
    first = await store.warm(login)
    assert first.source == "oracle"
    assert [s["conversation_id"] for s in first.summaries] == ["b", "c"]
    again = await store.get_window(login)
    assert again.source == "redis" and again.summaries == first.summaries
    assert [s["summary"] for s in (await store.get_window(other)).summaries] == ["other user's b"]

    # Update an existing summary and create a new one: Redis first, then Oracle.
    assert (await store.commit(login, "b", cs.build_record(
        login, "b", "summary b v2", "t", 3, 400, 400, "itest", 4000))).status == cs.COMMITTED
    assert (await store.commit(login, "d", cs.build_record(
        login, "d", "summary d", "t", 2, 500, 500, "itest", 5000))).status == cs.COMMITTED
    assert (await dal.get_conversation_summary_state(login, "d")) is None
    assert redis.ttl(cs.item_key(login, "d")) == -1
    report = await store.flush(30)
    assert report.remaining == 0
    b_row = await dal.get_conversation_summary_state(login, "b")
    d_row = await dal.get_conversation_summary_state(login, "d")
    assert b_row["summary"] == "summary b v2" and b_row["consolidated_through_ts_ms"] == 400
    assert d_row["summary"] == "summary d"
    assert b_row["fence"].startswith("2|")  # VERSION_NUMBER bumped
    assert 0 < redis.ttl(cs.item_key(login, "d")) <= 300
    assert [s["conversation_id"] for s in (await store.get_window(login)).summaries] == ["d", "b"]

    # Fenced write: a stale fence never overwrites.
    fence = await dal.get_conversation_summary_fence(login, "a")
    await dal.upsert_conversation_summary(
        login_id=login, conversation_id="a", summary_content="direct write",
        topic=None, source_turn_count=2, consolidated_through_ts_ms=150,
        summary_timestamp_ms=150, model_name="itest")
    rec_a = cs.build_record(login, "a", "stale writer", None, 2, 160, 160, "itest")
    assert await dal.write_conversation_summary_fenced(login, "a", rec_a, fence) == "conflict"

    # A later Oracle summary supersedes an older pending Redis copy.
    await store.commit(login, "a", cs.build_record(login, "a", "older pending", None, 2, 120, 120, "itest"))
    assert await store.persist_one(login, "a") == cs.SUPERSEDED
    assert (await dal.get_conversation_summary_state(login, "a"))["summary"] == "direct write"

    # Two "pods" updating concurrently; a restarted store persists leftovers.
    pod1, pod2 = make_store(), make_store()
    await asyncio.gather(*[
        pod.commit(login, "e", cs.build_record(login, "e", f"e through {t}", None, 2, t, t, "itest", 6000))
        for pod, t in ((pod1, 610), (pod2, 620), (pod1, 600))
    ])
    restarted = make_store()
    await asyncio.gather(pod1.flush(30), restarted.flush(30))
    assert (await dal.get_conversation_summary_state(login, "e"))["summary"] == "e through 620"
    assert redis.zscore(f"{cs.KEY_PREFIX}:dirty", cs.dirty_member(login, "e")) is None
