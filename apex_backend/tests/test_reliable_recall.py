"""Reliable recall (memory/recall, PAST_CONTEXT_RELIABLE_RECALL_ENABLED). Fakes only.

Against the real models: test_reliable_recall_live.py.
"""

import asyncio

import pytest

from app.features.memory import chat_hooks as rc
from app.features.memory.config import reliable_recall_enabled
from app.features.memory.recall import prompt as rp, service as rs
from app.features.memory.search import conversation_consent as cc
from tests.test_conversation_consent import (
    BUDGET, CONV, KAFKA, LOGIN, WEAK, ListRedis, World, find, hit, ids, manager, says,
)

FLAG = "PAST_CONTEXT_RELIABLE_RECALL_ENABLED"
ASK = "what max.poll.records value did I share earlier?"
FAILED = {"conversation_id": "conv-failed", "summary": "The user asked for a value. It was not found.",
          "snippets": [ASK, "I could not find it."], "score": 0.9}


class RecallWorld(World):
    """World with the switch on; the judge says yes to the chats in self.holds."""

    def __init__(self):
        super().__init__()
        self.holds, self.keyword, self.marked, self.judged = {"lowered to 100": "lowered to 100"}, [], [], 0
        self.judge_error = None

    def services(self):
        services = super().services()
        joint = services.chat

        def chat(messages, **kw):
            if kw.get("call_site") != "past_context_judge":
                return joint(messages, **kw)
            self.judged += 1
            if self.judge_error:
                raise self.judge_error
            text = messages[1]["content"]
            return "ANSWER: " + next((a for part, a in self.holds.items() if part in text), "NONE")

        services.chat = chat
        services.recall = rs.Recall(by_keywords=lambda m: [dict(r) for r in self.keyword],
                                    mark_failed=self.marked.append)
        return services


@pytest.fixture
def w():
    return RecallWorld()


# --- the switch ---------------------------------------------------------------


def test_off_by_default_and_read_at_call_time(monkeypatch):
    monkeypatch.delenv(FLAG, raising=False)
    assert not reliable_recall_enabled()
    monkeypatch.setenv(FLAG, "true")
    assert reliable_recall_enabled()


@pytest.mark.parametrize("value, on", [("false", False), ("true", True)])
def test_the_switch_reaches_the_chat_turn(monkeypatch, value, on):
    monkeypatch.setenv(FLAG, value)
    mm = manager()
    monkeypatch.setattr(rc, "_past_context_setup", lambda *a: (mm, None))
    services = rc._conversation_consent_services(LOGIN, CONV, True, False)
    assert (services.recall is not None) is on


def test_off_searches_as_before(monkeypatch):
    monkeypatch.setenv(FLAG, "false")
    records, _ = find(manager([hit(f"c{n}", f"text {n}", 0.9 - n / 100) for n in range(10)]))
    assert len(records) == 5


# --- finding the chat -----------------------------------------------------------


def test_failed_attempts_do_not_hide_the_answer(w):
    w.records = [dict(FAILED, conversation_id=f"f{n}") for n in range(5)] + [KAFKA]
    assert w.send(ASK, says()).ask == cc.CONSENT_QUESTION
    assert w.store.offer(LOGIN, CONV).chat_ids == ["conv-kafka"]


def test_more_than_one_group_is_searched_for_a_question_about_the_past(w):
    w.set(cc.ON)
    w.records = [dict(FAILED, conversation_id=f"f{n}") for n in range(12)] + [KAFKA]
    assert ids(w.send(ASK, says())) == ["conv-kafka"]


def test_failed_attempts_picked_by_the_joint_check_are_dropped(w):
    w.set(cc.ON)
    w.records = [FAILED, KAFKA]
    assert ids(w.send(ASK, says("START", "1"))) == ["conv-kafka"]


def test_a_confirmed_pick_costs_one_more_call(w):
    w.set(cc.ON)
    w.records = [KAFKA, BUDGET, FAILED]
    assert ids(w.send(ASK, says(chats="1"))) == ["conv-kafka"] and w.judged == 1


def test_keywords_find_what_the_vector_search_does_not_hold(w):
    w.set(cc.ON)
    w.records, w.keyword = [], [dict(KAFKA, score=None)]
    assert ids(w.send(ASK, says())) == ["conv-kafka"]


def test_a_judged_weak_match_may_be_asked_about(w):
    w.records = [WEAK]
    assert w.send(ASK, says()).ask == cc.CONSENT_QUESTION


def test_ordinary_messages_are_not_judged(w):
    w.records = [KAFKA]
    turn = w.send("What is max.poll.records?", says())
    assert turn.ask is None and turn.note == "" and w.judged == 0 and w.marked == []


def test_judging_down_keeps_the_joint_choice(w):
    w.set(cc.ON)
    w.judge_error = RuntimeError("down")
    assert ids(w.send(ASK, says(chats="1"))) == ["conv-kafka"]


def test_the_profile_still_comes_first(w):
    turn = w.send("What did I tell you earlier about my manager?", says(chats="1", found="Hemang Shah"))
    assert turn.ask is None and turn.summaries == [] and w.judged == 0


def test_the_questions_own_words_are_not_the_answer(w):
    """A failed attempt earlier in this chat repeats them."""
    w.set(cc.ON)
    w.history = [{"role": "user", "content": ASK}, {"role": "assistant", "content": "I could not find it."}]
    assert ids(w.send(ASK, says(found="max.poll.records value"))) == ["conv-kafka"]


# --- consent and honesty ----------------------------------------------------------


@pytest.mark.parametrize("state", [cc.ASKED, cc.OFF])
def test_refused_or_ignored_stays_off_and_says_so(w, state):
    w.set(state)
    turn = w.send(ASK, says())
    assert turn.ask is None and turn.summaries == [] and turn.details == ""
    assert turn.note == rp.NOTE_SWITCHED_OFF and w.state() == state


def test_nothing_found_is_said_and_noted(w):
    w.holds = {}
    turn = w.send(ASK, says())
    assert turn.note == rp.NOTE_NOT_FOUND and turn.ask is None and w.marked == [ASK] and w.state() is None


def test_a_failed_lookup_is_not_noted_as_nothing_found(w):
    w.records, w.ok = [], False
    assert w.send(ASK, says()).note == cc.NOTE_LOOKUP_FAILED and w.marked == []


def test_stop_needs_a_word_that_says_so(w):
    w.set(cc.ON)
    assert ids(w.send(ASK, says("STOP"))) == ["conv-kafka"] and w.state() == cc.ON
    w.send("Don\u2019t use my old chats", says("STOP"))
    assert w.state() == cc.OFF


def test_yes_uses_a_chat_only_keywords_found(w):
    w.records, w.keyword = [], [dict(BUDGET, snippets=["42 lakh agreed"], score=None)]
    w.holds = {"42 lakh": "42 lakh"}
    assert w.send("what budget did I share earlier?", says()).ask
    assert ids(w.send("yes")) == ["conv-budget"]


# --- rules ------------------------------------------------------------------------


@pytest.mark.parametrize("message", [
    "the gold price i shared", "what did I give you", "I've noted a number", "gold ka bhav bataya tha",
    "मैंने क्या बताया था", "I told you already",
])
def test_wordings_about_the_past(message):
    assert rs.refers_to_past(message) or cc.mentions_past(message)


@pytest.mark.parametrize("message", ["Share a template", "How do I share a file?", "Send a mail to HR", "What is gold?"])
def test_wordings_that_are_not(message):
    assert not rs.refers_to_past(message)


@pytest.mark.parametrize("message, own", [
    ("which days do my classes run", True), ("meri flight kab hai", True), ("How do I report margins?", False),
    ("Give me tips", False), ("What is Kafka?", False),
])
def test_about_the_user(message, own):
    assert rs.about_the_user(message) is own


@pytest.mark.parametrize("reply, found", [
    ("ANSWER: 75,000 rupees", True), ("**ANSWER:** \"75000 rupees\"", True), ("ANSWER: NONE", False),
    ("ANSWER: gold price", False),           # only the question's words
    ("ANSWER: 82,000 dollars", False),       # not in the chat
    ("no idea", False), ("", False),
])
def test_the_answer_must_be_copied_and_new(reply, found):
    assert (rs.read_answer(reply, "Gold is 75,000 rupees per 10 grams", "what gold price?") is not None) is found


def test_noted_failures_rank_last_but_a_chat_with_more_stays():
    def message(conv, text, score, role="user"):
        return dict(hit(conv, text, score, "turn"), role=role)
    hits = [message("f", "gold?", 0.9), message("f", "not found", 0.8, "assistant"), message("mixed", "gold?", 0.85),
            message("mixed", "gold is 75000", 0.6), message("gold", "gold 75000", 0.7)]
    failed = {rs.FailedAttempts.mark("f", "Gold? "), rs.FailedAttempts.mark("mixed", "gold?")}
    assert [h["conversation_id"] for h in rs.rank_hits(hits, failed)] == ["mixed", "gold", "mixed", "f", "f"]
    assert rs.rank_hits(hits, set())[0]["conversation_id"] == "f"


def test_failed_attempts_hold_no_text_and_survive_redis_down():
    redis = ListRedis()
    attempts = rs.FailedAttempts(lambda: redis, 100)
    attempts.add(LOGIN, CONV, "secret question")
    assert attempts.all(LOGIN) == {rs.FailedAttempts.mark(CONV, "secret question")}
    assert "secret" not in repr(redis.data) and attempts.all("bob") == set()

    def down():
        raise ConnectionError
    broken = rs.FailedAttempts(down, 100)
    broken.add(LOGIN, CONV, "x")
    assert broken.all(LOGIN) == set()


def test_keyword_search_leaves_out_deleted_chats(monkeypatch):
    mm = manager()

    async def deleted(_login):
        return {"gone"}

    async def turns(login, keywords, conversation_id, limit, include_current):
        assert login == LOGIN and conversation_id == CONV and include_current is False
        return [{"conversation_id": c, "ts": 1, "user": f"gold {c}", "assistant": ""} for c in ("gone", "kept")]

    mm.deleted_conversation_ids, mm._find_raw_turns = deleted, turns
    found = asyncio.run(mm.find_past_chats_by_keywords(LOGIN, "gold price", CONV))
    assert [r["conversation_id"] for r in found] == ["kept"]


def test_nothing_personal_is_logged(w, caplog):
    caplog.set_level("DEBUG")
    w.send(ASK, says())
    assert "max.poll" not in caplog.text and "lowered" not in caplog.text
