"""Past-conversation search (search_past_conversations).

The backend copies each turn to Redis (raw_turn_store.py) and Oracle; the
model can search the user's own earlier messages by keyword when the memory
summaries do not answer a question. Fakes only: no server, no model calls.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from apex_backend.episodic_memory import raw_turn_store as rts
from apex_backend.episodic_memory import turn_search
from apex_backend.episodic_memory.memory_manager import MemoryManager

LOGIN, OTHER = "alice", "bob"
CURRENT, OLDER = "conv-now", "conv-old"
DAY = 86_400_000


class FakeRedis:
    """The list / sorted-set / expiry commands the raw turn store uses."""

    def __init__(self):
        self.lists, self.zsets, self.ttl = {}, {}, {}
        self.fail = False

    def pipeline(self):
        return FakePipeline(self)

    def zrevrange(self, key, start, stop):
        if self.fail:
            raise ConnectionError("redis down")
        items = sorted(self.zsets.get(key, {}).items(), key=lambda kv: kv[1], reverse=True)
        return [k.encode() for k, _ in items[start:stop + 1]]


class FakePipeline:
    def __init__(self, redis):
        self.redis, self.ops = redis, []

    def __getattr__(self, name):
        def queue(*args):
            self.ops.append((name, args))
            return self
        return queue

    def execute(self):
        r = self.redis
        if r.fail:
            raise ConnectionError("redis down")
        out = []
        for name, args in self.ops:
            if name == "rpush":
                r.lists.setdefault(args[0], []).append(args[1].encode())
                out.append(len(r.lists[args[0]]))
            elif name == "ltrim":
                key, start, _ = args
                r.lists[key] = r.lists.get(key, [])[start:]
                out.append(True)
            elif name == "expire":
                r.ttl[args[0]] = args[1]
                out.append(True)
            elif name == "zadd":
                r.zsets.setdefault(args[0], {}).update(args[1])
                out.append(1)
            elif name == "lrange":
                out.append(list(r.lists.get(args[0], [])))
        return out


class FakeOracle:
    """Raw turns as Oracle EM_MESSAGE_EMBEDDINGS holds them."""

    def __init__(self):
        self.turns = []          # (login, conversation, ts, user, assistant)
        self.searches = []
        self.fail = False

    def add(self, login, conversation, ts, user, assistant):
        self.turns.append((login, conversation, ts, user, assistant))

    async def get_memories_by_conversation(self, conversation_id, login_id, limit=50,
                                           after_timestamp_ms=None):
        rows = []
        for login, conv, ts, user, assistant in self.turns:
            if login == login_id and conv == conversation_id:
                for role, text in (("user", user), ("assistant", assistant)):
                    rows.append(SimpleNamespace(role=role, content=text, timestamp_ms=ts))
        return rows

    async def search_turns_by_keywords(self, login_id, keywords, limit=100):
        self.searches.append((login_id, list(keywords)))
        if self.fail:
            return None
        found = [
            {"conversation_id": conv, "ts": ts, "user": user, "assistant": assistant}
            for login, conv, ts, user, assistant in self.turns
            if login == login_id and any(k in (user + " " + assistant).lower() for k in keywords)
        ]
        return sorted(found, key=lambda t: t["ts"], reverse=True)[:limit]


def make_manager(max_turns=5, max_chars=3000):
    manager = MemoryManager.__new__(MemoryManager)
    manager.config = SimpleNamespace(
        raw_turn_search_enabled=True, raw_turn_search_max_turns=max_turns,
        raw_turn_search_max_chars=max_chars, raw_turn_redis_max_turns=500,
        redis_conversation_ttl_s=864000,
    )
    redis = FakeRedis()
    manager._raw_turn_store = rts.RawTurnStore(lambda: redis, ttl_s=864000)
    manager.oracle_dal = FakeOracle()
    return manager, redis, manager.oracle_dal


async def store_turn(manager, login, conv, ts, user, assistant, oracle=True):
    await manager.raw_turn_store.append(login, conv, ts, user, assistant)
    if oracle:
        manager.oracle_dal.add(login, conv, ts, user, assistant)


# ---------------------------------------------------------------------------
# Keywords and ranking

@pytest.mark.parametrize("query, expected", [
    ("When did I join NSE?", ["join", "nse"]),
    ("Do you remember what I told you about my manager Ravi?", ["manager", "ravi"]),
    ("I joined in September 2026", ["join", "september", "2026"]),
    ("what did we discuss earlier?", []),
])
def test_keywords(query, expected):
    assert rts.extract_keywords(query) == expected


def test_a_keyword_matches_words_that_start_with_it():
    turn = {"user": "I joined NSE back in September 2026", "assistant": "Noted."}
    assert rts.score_turn(turn, ["join"]) > 0
    assert rts.score_turn(turn, ["oin"]) == 0          # not inside a word
    assert rts.score_turn(turn, ["joined"]) > 0


def test_ranking_prefers_more_keywords_then_the_users_words_then_newer():
    turns = [
        {"conversation_id": "c", "ts": 1, "user": "NSE", "assistant": "joined"},
        {"conversation_id": "c", "ts": 2, "user": "nothing", "assistant": "NSE"},
        {"conversation_id": "c", "ts": 3, "user": "I joined NSE", "assistant": ""},
        {"conversation_id": "c", "ts": 4, "user": "unrelated", "assistant": "unrelated"},
    ]
    assert [t["ts"] for t in rts.rank(turns, ["join", "nse"])] == [3, 1, 2]


def test_snippet_keeps_the_part_around_the_keyword():
    text = "filler " * 200 + "I joined NSE in September 2026. " + "more " * 200
    piece = rts.snippet(text, ["nse"], 120)
    assert "NSE" in piece and len(piece) <= 122 and piece.startswith("…")


def test_results_name_the_date_and_the_conversation_and_ask_for_a_check():
    hits = [{"conversation_id": CURRENT, "ts": 1_797_259_824_149,
             "user": "I joined NSE back in September 2026", "assistant": "Noted."}]
    text = rts.format_results("when did I join nse", hits, ["join", "nse"], CURRENT, 3000)
    assert "this conversation" in text and "User: I joined NSE" in text
    assert "Dec 2026" in text
    assert "Check whether these answer" in text and "Do not guess" in text


def test_nothing_found_says_so():
    text = rts.format_results("salary", [], ["salary"], CURRENT, 3000)
    assert "No earlier messages match" in text and "Do not guess" in text


# ---------------------------------------------------------------------------
# The Redis copy

async def test_append_keeps_turns_in_order_with_expiry_and_index():
    manager, redis, _ = make_manager()
    store = manager.raw_turn_store
    await store.append(LOGIN, CURRENT, 100, "q1", "a1")
    await store.append(LOGIN, CURRENT, 200, "q2", "a2")
    await store.append(LOGIN, OLDER, 50, "old q", "old a")

    turns = (await store.get_turns(LOGIN, [CURRENT]))[CURRENT]
    assert [(t["ts"], t["user"], t["assistant"]) for t in turns] == [(100, "q1", "a1"), (200, "q2", "a2")]
    assert redis.ttl[rts.turns_key(LOGIN, CURRENT)] == 864000
    assert redis.ttl[rts.index_key(LOGIN)] == 864000
    assert await store.recent_conversations(LOGIN) == [CURRENT, OLDER]
    assert await store.recent_conversations(OTHER) == []


async def test_only_the_last_turns_are_kept_per_conversation():
    redis = FakeRedis()
    store = rts.RawTurnStore(lambda: redis, ttl_s=60, max_turns_per_conversation=3)
    for ts in range(1, 6):
        await store.append(LOGIN, CURRENT, ts, f"q{ts}", "a")
    turns = (await store.get_turns(LOGIN, [CURRENT]))[CURRENT]
    assert [t["ts"] for t in turns] == [3, 4, 5]


async def test_redis_failures_never_raise():
    manager, redis, _ = make_manager()
    redis.fail = True
    store = manager.raw_turn_store
    assert await store.append(LOGIN, CURRENT, 1, "q", "a") is False
    assert await store.get_turns(LOGIN, [CURRENT]) is None
    assert await store.recent_conversations(LOGIN) == []


# ---------------------------------------------------------------------------
# The search: current conversation first, Redis before Oracle

async def test_current_conversation_from_redis_first():
    manager, _, oracle = make_manager(max_turns=1)
    await store_turn(manager, LOGIN, OLDER, 1 * DAY, "I joined NSE in 2025", "Noted.")
    await store_turn(manager, LOGIN, CURRENT, 2 * DAY, "I joined NSE in September 2026", "Noted.")

    text = await manager.search_raw_turns(LOGIN, "when did I join NSE", CURRENT)

    assert "September 2026" in text and "this conversation" in text
    assert "2025" not in text
    assert oracle.searches == []                       # Redis was enough


async def test_older_conversations_when_the_current_one_has_no_answer():
    manager, _, oracle = make_manager()
    await store_turn(manager, LOGIN, CURRENT, 2 * DAY, "Tell me about Kafka", "Kafka is a log.")
    await store_turn(manager, LOGIN, OLDER, 1 * DAY, "My manager is Ravi Kumar", "Noted.")

    text = await manager.search_raw_turns(LOGIN, "who is my manager", CURRENT)

    assert "Ravi Kumar" in text and "an earlier conversation" in text


async def test_oracle_finds_what_redis_no_longer_holds():
    manager, _, oracle = make_manager()
    # Only in Oracle: the Redis copy expired (or predates this feature).
    oracle.add(LOGIN, OLDER, 1 * DAY, "My manager is Ravi Kumar", "Noted.")

    text = await manager.search_raw_turns(LOGIN, "manager", CURRENT)

    assert "Ravi Kumar" in text
    assert oracle.searches == [(LOGIN, ["manager"])]


async def test_current_conversation_falls_back_to_oracle():
    manager, _, oracle = make_manager(max_turns=1)
    oracle.add(LOGIN, CURRENT, 1 * DAY, "I joined NSE in September 2026", "Noted.")

    text = await manager.search_raw_turns(LOGIN, "join nse", CURRENT)

    assert "this conversation" in text and "September 2026" in text


async def test_a_turn_in_redis_and_oracle_is_returned_once():
    manager, _, _ = make_manager()
    await store_turn(manager, LOGIN, OLDER, 1 * DAY, "My manager is Ravi Kumar", "Noted.")
    text = await manager.search_raw_turns(LOGIN, "manager ravi", CURRENT)
    assert text.count("Ravi Kumar") == 1


async def test_another_users_messages_are_never_returned():
    manager, _, oracle = make_manager()
    await store_turn(manager, OTHER, OLDER, 1 * DAY, "My manager is Ravi Kumar", "Noted.")
    await store_turn(manager, OTHER, CURRENT, 1 * DAY, "My manager is Ravi Kumar", "Noted.")

    text = await manager.search_raw_turns(LOGIN, "manager", CURRENT)

    assert "Ravi" not in text and "No earlier messages match" in text
    assert all(login == LOGIN for login, _ in oracle.searches)


async def test_results_stay_within_the_size_limit():
    manager, _, _ = make_manager(max_turns=10, max_chars=1200)
    for i in range(10):
        await store_turn(manager, LOGIN, OLDER, i, f"Kafka question {i} " + "x" * 300,
                         "Kafka answer " + "y" * 600)
    text = await manager.search_raw_turns(LOGIN, "kafka", CURRENT)
    body = text.split("\n\n", 1)[1].rsplit("\n\nCheck whether", 1)[0]
    assert len(body) <= 1200 + 200 and text.count("Kafka question") >= 1


async def test_redis_down_still_searches_oracle():
    manager, redis, oracle = make_manager()
    oracle.add(LOGIN, CURRENT, 1 * DAY, "My manager is Ravi Kumar", "Noted.")
    redis.fail = True
    text = await manager.search_raw_turns(LOGIN, "manager", CURRENT)
    assert "Ravi Kumar" in text


async def test_counting_past_hits_ignores_the_current_conversation():
    """Decides whether to offer a search (past_context.py); returns no text."""
    manager, _, oracle = make_manager()
    await store_turn(manager, LOGIN, CURRENT, 2 * DAY, "My manager is Ravi Kumar", "Noted.")
    assert await manager.count_past_raw_turn_hits(LOGIN, "manager", CURRENT) == 0

    oracle.add(LOGIN, OLDER, 1 * DAY, "My manager was Asha", "Noted.")
    oracle.add(LOGIN, CURRENT, 2 * DAY, "My manager is Ravi Kumar", "Noted.")
    assert await manager.count_past_raw_turn_hits(LOGIN, "manager", CURRENT) == 1
    assert await manager.count_past_raw_turn_hits(OTHER, "manager", CURRENT) == 0
    assert await manager.count_past_raw_turn_hits(LOGIN, "what did we discuss", CURRENT) == 0


async def test_a_question_without_search_words_asks_for_better_words():
    manager, _, oracle = make_manager()
    text = await manager.search_raw_turns(LOGIN, "what did we discuss earlier", CURRENT)
    assert "No search words" in text and oracle.searches == []


# ---------------------------------------------------------------------------
# Ingest writes the Redis copy with the Oracle timestamp

async def test_ingest_writes_redis_copy_with_the_oracle_timestamp():
    manager, _, _ = make_manager()
    manager.config.semantic_search_enabled = True
    manager.config.summary_enabled = False
    manager._store_in_qdrant = AsyncMock()
    manager._store_in_oracle = AsyncMock()
    manager._ingest_queue = asyncio.Queue()

    await manager.ingest_turn(LOGIN, CURRENT, "I joined NSE", "Noted.")

    [turn] = (await manager.raw_turn_store.get_turns(LOGIN, [CURRENT]))[CURRENT]
    assert (turn["user"], turn["assistant"]) == ("I joined NSE", "Noted.")
    assert manager._store_in_oracle.await_args.kwargs["turn_ts"] == turn["ts"]


async def test_temporary_chat_is_not_copied():
    manager, redis, _ = make_manager()
    manager.config.semantic_search_enabled = True
    await manager.ingest_turn(LOGIN, CURRENT, "secret", "ok", temporary_chat=True)
    assert redis.lists == {}


async def test_copy_is_written_when_semantic_search_is_off():
    manager, _, _ = make_manager()
    manager.config.semantic_search_enabled = False
    manager.config.summary_enabled = False
    await manager.ingest_turn(LOGIN, CURRENT, "I joined NSE", "Noted.")
    assert (await manager.raw_turn_store.get_turns(LOGIN, [CURRENT]))[CURRENT]


# ---------------------------------------------------------------------------
# Binding per turn (turn_search) and the marker line of direct chat

def test_search_is_unavailable_unless_bound():
    assert not turn_search.available()
    assert turn_search.search("nse").startswith("[ERROR]")
    token = turn_search.bind(lambda q: f"results for {q}")
    try:
        assert turn_search.available()
        assert turn_search.search("  nse  ") == "results for nse"
        assert turn_search.search("").startswith("[ERROR]")
    finally:
        turn_search.unbind(token)
    assert not turn_search.available()


def test_a_failing_search_tells_the_model_not_to_guess():
    def broken(query):
        raise TimeoutError("slow")
    token = turn_search.bind(broken)
    try:
        assert "Do not guess" in turn_search.search("nse")
    finally:
        turn_search.unbind(token)


@pytest.mark.parametrize("text, words", [
    ("SEARCH_PAST_CONVERSATIONS: join NSE", "join NSE"),
    ("  search_past_conversations: <manager name>\nextra", "manager name"),
    ("SEARCH_PAST_CONVERSATIONS:", ""),
    ("You joined NSE in September 2026.", None),
])
def test_parse_marker(text, words):
    assert turn_search.parse_marker(text) == words


@pytest.mark.parametrize("message, expected", [
    ("When did I join NSE?", True),
    ("what's my manager's name", True),
    ("Do you remember the Kafka topic?", True),
    ("What did we decide last time?", True),
    ("What is the capital of France?", False),
    ("hi", False),
    ("Explain BB84 in simple terms", False),
])
def test_mentions_user(message, expected):
    assert turn_search.mentions_user(message) is expected


@pytest.mark.parametrize("reply, words", [
    ("SEARCH: years of experience", "years of experience"),
    ("search: <manager name>\nmore", "manager name"),
    ("ANSWER", None),
    ("SEARCH:", None),
    ("", None),
])
def test_decision_words(reply, words):
    assert turn_search.decision_words(reply) == words


def test_memory_for_decision_takes_only_the_memory_block():
    system = "Mode text.\n\n## LONG-TERM MEMORY CONTEXT (background only)\n" + "x" * 9000
    memory = turn_search.memory_for_decision(system)
    assert memory.startswith("## LONG-TERM MEMORY CONTEXT") and len(memory) == 6000
    assert turn_search.memory_for_decision("Mode text only") == ""
