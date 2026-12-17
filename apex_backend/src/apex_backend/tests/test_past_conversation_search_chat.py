"""The chat side of the past-conversation search.

Direct chat (libs.agent.core.run_direct_chat) asks for a search with a marker
line that never reaches the user; the agent gets search_past_conversations
as a tool; chat.memory_integration offers either only to a verified user. Fakes only.
"""

import asyncio
from types import SimpleNamespace

import pytest

import apex_backend.libs.agent.core as ua
import apex_backend.libs.tools as ut
from apex_backend.chat import memory_integration as rc
from apex_backend.episodic_memory import turn_search

MARKER = turn_search.DIRECT_CHAT_MARKER


class ScriptedStream:
    """stream_chat stand-in: each call streams the next scripted reply in pieces."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, messages, temperature=0.5, max_tokens=4096, on_token=None, call_site=None):
        self.calls.append([dict(m) for m in messages])
        reply = self.replies.pop(0)
        for i in range(0, len(reply), 7):
            if on_token:
                on_token(reply[i:i + 7])
        return reply


@pytest.fixture
def searches():
    seen = []

    def searcher(query):
        seen.append(query)
        return f'1 earlier message(s) found for "{query}":\n[1] User: I joined NSE in September 2026'

    token = turn_search.bind(searcher)
    yield seen
    turn_search.unbind(token)


class Decision:
    """chat() stand-in for the search decision call."""

    def __init__(self, reply="ANSWER"):
        self.reply, self.calls = reply, []

    def __call__(self, messages, temperature=0.0, max_tokens=40, call_site=None):
        self.calls.append((messages, call_site))
        return self.reply


def run(monkeypatch, stream, question="When did I join NSE?", decision=None, intent_system=None):
    monkeypatch.setattr(ua, "stream_chat", stream)
    decision = decision or Decision()
    monkeypatch.setattr(ua, "chat", decision)
    shown = []
    result = ua.run_direct_chat(question, [], stream_callback=shown.append,
                                intent_system=intent_system, generate_followups=False)
    return result, "".join(shown)


def test_decides_to_search_then_answers_from_the_results(monkeypatch, searches):
    stream = ScriptedStream("You joined NSE in September 2026.")
    decision = Decision("SEARCH: join NSE")
    result, shown = run(monkeypatch, stream, decision=decision)

    assert decision.calls[0][1] == "memory_search_decision"
    assert searches == ["join NSE"]
    assert shown == "You joined NSE in September 2026."
    assert result["tool_calls"] == [{"tool": "search_past_conversations",
                                     "args": {"query": "join NSE"}}]
    # The answering request carries the results and the instruction to check them.
    follow_up = stream.calls[0][-1]["content"]
    assert "I joined NSE in September 2026" in follow_up
    assert "When did I join NSE?" in follow_up
    assert MARKER in follow_up                    # one more search is allowed


def test_decision_answer_streams_as_before(monkeypatch, searches):
    decision = Decision("ANSWER")
    result, shown = run(monkeypatch, ScriptedStream("Use s[::-1]."),
                        "How do I reverse a string?", decision)
    assert len(decision.calls) == 1 and searches == []
    assert shown == "Use s[::-1]." and result["tool_calls"] == []


def test_messages_not_about_the_user_skip_the_decision(monkeypatch, searches):
    decision = Decision("SEARCH: france")
    result, shown = run(monkeypatch, ScriptedStream("Paris."),
                        "What is the capital of France?", decision)
    assert decision.calls == [] and searches == [] and shown == "Paris."


def test_the_decision_sees_the_memory_context(monkeypatch, searches):
    decision = Decision("ANSWER")
    memory = "## LONG-TERM MEMORY CONTEXT (background only)\nThe user joined NSE in 2026."
    run(monkeypatch, ScriptedStream("In 2026."), decision=decision,
        intent_system="Be brief.\n\n" + memory)
    sent = decision.calls[0][0][1]["content"]
    assert "The user joined NSE in 2026." in sent and "Be brief." not in sent


def test_one_more_search_when_the_first_does_not_answer(monkeypatch, searches):
    stream = ScriptedStream(f"{MARKER} joined company", "You joined NSE in September 2026.")
    result, shown = run(monkeypatch, stream, decision=Decision("SEARCH: nse"))
    assert searches == ["nse", "joined company"]
    assert shown == "You joined NSE in September 2026."
    assert "Do not search again" in stream.calls[1][-1]["content"]


def test_after_two_searches_it_says_it_could_not_find_it(monkeypatch, searches):
    stream = ScriptedStream(f"{MARKER} joined", f"{MARKER} again")
    result, shown = run(monkeypatch, stream, decision=Decision("SEARCH: nse"))
    assert searches == ["nse", "joined"]
    assert "couldn't find that in our past conversations" in result["answer"]
    assert MARKER not in shown


def test_a_short_reply_that_looks_like_the_start_of_the_marker_is_still_shown(monkeypatch, searches):
    result, shown = run(monkeypatch, ScriptedStream("SEARCH"), decision=Decision("SEARCH: nse"))
    assert shown == "SEARCH"


def test_without_a_bound_search_nothing_changes(monkeypatch):
    decision = Decision("SEARCH: nse")
    stream = ScriptedStream("You told me nothing about that.")
    result, shown = run(monkeypatch, stream, decision=decision)
    assert decision.calls == []
    assert shown == "You told me nothing about that." and result["tool_calls"] == []


# ---------------------------------------------------------------------------
# The agent's tool

def test_tool_is_offered_only_when_bound(searches):
    names = [t.name for t in ut.get_enabled_tools(ut.FileStore())]
    assert "search_past_conversations" in names
    out = ut.run_tool("search_past_conversations", {"query": "nse"}, ut.FileStore())
    assert "I joined NSE" in out and searches == ["nse"]


def test_tool_is_hidden_without_a_verified_user():
    names = [t.name for t in ut.get_enabled_tools(ut.FileStore())]
    assert "search_past_conversations" not in names
    out = ut.run_tool("search_past_conversations", {"query": "nse"}, ut.FileStore())
    assert out.startswith("[ERROR]")


# ---------------------------------------------------------------------------
# chat.memory_integration: who gets the search

class FakeManager:
    def __init__(self, enabled=True):
        self.config = SimpleNamespace(raw_turn_search_enabled=enabled, memory_retrieval_timeout_s=2)
        self.calls = []

    async def search_raw_turns(self, login_id, query, conversation_id):
        self.calls.append((login_id, query, conversation_id))
        return "results"

    def run_coroutine_threadsafe(self, coro, timeout=None):
        return asyncio.run(coro)


@pytest.mark.parametrize("profile_access, temporary, enabled, login, consented", [
    (False, False, True, "alice", True),     # identity not verified
    (True, True, True, "alice", True),       # temporary chat
    (True, False, False, "alice", True),     # switched off
    (True, False, True, "", True),           # no user
    (True, False, True, "alice", False),     # the user has not agreed (past_context.py)
])
def test_not_offered(monkeypatch, profile_access, temporary, enabled, login, consented):
    monkeypatch.setattr(rc, "_get_memory_manager", lambda: FakeManager(enabled))
    assert rc._bind_past_conversation_search(
        login, "c1", profile_access, temporary, consented=consented) is None
    assert not turn_search.available()


def test_offered_to_a_verified_user_who_agreed_and_tied_to_that_user(monkeypatch):
    manager = FakeManager()
    monkeypatch.setattr(rc, "_get_memory_manager", lambda: manager)
    token = rc._bind_past_conversation_search("alice", "c1", True, False, consented=True)
    try:
        assert turn_search.search("nse") == "results"
        assert manager.calls == [("alice", "nse", "c1")]
        assert turn_search.agreed_words() is None
    finally:
        turn_search.unbind(token)
    assert not turn_search.available()


def test_agreed_search_words_skip_the_decision_call(monkeypatch):
    """The user agreed to a search offer: direct chat searches for its words."""
    seen = []

    def searcher(query):
        seen.append(query)
        return '1 earlier message(s) found:\n[1] User: I joined NSE in September 2026'

    token = turn_search.bind(searcher, "join NSE")
    try:
        decision = Decision("ANSWER")
        result, shown = run(monkeypatch, ScriptedStream("You joined NSE in September 2026."),
                            "When did I join?", decision)
    finally:
        turn_search.unbind(token)
    assert decision.calls == [] and seen == ["join NSE"]
    assert shown == "You joined NSE in September 2026."
