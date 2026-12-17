"""Conversation summaries are updated, not regenerated (memory_manager.py).

Consolidation merges the stored summary with only the turns added since it
was written, in chunks that fit the model context, capped in length.
Fakes only: no server, no model calls.
"""

from types import SimpleNamespace

import pytest

import apex_backend.libs.llm as llm_client
from apex_backend.episodic_memory.memory_manager import MemoryManager
from apex_backend.episodic_memory.oracle_dal import MemoryEntry
from apex_backend.tests.test_conversation_summary_store import make_store

LOGIN = "alice"
CONV = "conv-1"


class FakeOracle:
    """Raw turns, the stored summary and the consolidation mark."""

    def __init__(self):
        self.turns = []
        self.summary = None
        self.saved = []
        self.marked = []
        self.fail_read = False
        self.fetch_args = []

    def add_turn(self, ts, user, assistant):
        for role, text in (("user", user), ("assistant", assistant)):
            self.turns.append(MemoryEntry(
                message_id=f"{ts}-{role}", conversation_id=CONV, login_id=LOGIN,
                role=role, content=text, timestamp_ms=ts,
            ))

    async def get_memories_by_conversation(self, conversation_id, login_id, limit=50,
                                           after_timestamp_ms=None):
        self.fetch_args.append(after_timestamp_ms)
        rows = [t for t in self.turns
                if t.conversation_id == conversation_id and t.login_id == login_id
                and (not after_timestamp_ms or t.timestamp_ms > after_timestamp_ms)]
        return sorted(rows, key=lambda t: t.timestamp_ms)[:limit]

    async def get_conversation_summary_state(self, login_id, conversation_id):
        if self.fail_read:
            raise RuntimeError("ORA-03113")
        return dict(self.summary) if self.summary else None

    async def upsert_conversation_summary(self, **fields):
        self.saved.append(fields)
        self.summary = {
            "summary": fields["summary_content"],
            "topic": fields.get("topic"),
            "source_turn_count": fields["source_turn_count"],
            "consolidated_through_ts_ms": fields["consolidated_through_ts_ms"],
        }
        return True

    async def delete_episodic_summaries_by_conversation(self, conversation_id, login_id):
        pass

    async def mark_conversation_consolidated(self, conversation_id, through):
        self.marked.append(through)


class FakeModel:
    """Records each request; answers with a reply function."""

    def __init__(self, reply=None):
        self.calls = []
        self.reply = reply or (lambda messages: "Merged summary.")

    def __call__(self, messages, temperature=0.0, max_tokens=1024, **kwargs):
        self.calls.append((messages, kwargs.get("call_site")))
        return self.reply(messages)


def make_manager(monkeypatch, model, limit=2000, chunk=5000, max_chars=120000):
    manager = MemoryManager.__new__(MemoryManager)
    manager.config = SimpleNamespace(
        conversation_summary_hybrid_enabled=False,
        memory_consolidation_max_chars=max_chars,
        memory_consolidation_chunk_chars=chunk,
        memory_conversation_summary_max_chars=limit,
        memory_delete_raw_turns_after_consolidation=False,
    )
    manager.oracle_dal = FakeOracle()
    manager.qdrant_client = None
    manager.episodic_upserts = []

    async def upsert(login_id, conversation_id, summary):
        manager.episodic_upserts.append(summary)

    manager._upsert_episodic_summary = upsert
    monkeypatch.setattr(llm_client, "chat", model)
    return manager, manager.oracle_dal


def user_content(call):
    return call[0][1]["content"]


async def consolidate(manager, last_ts):
    await manager._consolidate_conversation(CONV, LOGIN, last_ts)


# ---------------------------------------------------------------------------

async def test_first_summary_uses_all_turns(monkeypatch):
    model = FakeModel(lambda m: "Alice asked about QKD; BB84 was explained.")
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(100, "What is QKD?", "Quantum key distribution, e.g. BB84.")

    await consolidate(manager, 100)

    assert len(model.calls) == 1
    assert "Current summary:\n(none yet)" in user_content(model.calls[0])
    assert "user: What is QKD?" in user_content(model.calls[0])
    assert oracle.fetch_args == [None]
    saved = oracle.saved[-1]
    assert saved["summary_content"] == "Alice asked about QKD; BB84 was explained."
    assert saved["consolidated_through_ts_ms"] == 100
    assert saved["source_turn_count"] == 2
    assert oracle.marked == [100]


async def test_update_merges_stored_summary_with_only_new_turns(monkeypatch):
    model = FakeModel(lambda m: "QKD and BB84 were explained; then a precise style was requested.")
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(100, "What is QKD?", "Quantum key distribution, e.g. BB84.")
    oracle.add_turn(200, "Answer precisely from now on.", "Understood.")
    oracle.summary = {"summary": "QKD and BB84 were explained.", "topic": "Quantum",
                      "source_turn_count": 2, "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    sent = user_content(model.calls[0])
    assert "Current summary:\nQKD and BB84 were explained." in sent
    assert "Answer precisely" in sent
    assert "What is QKD?" not in sent          # old turns are not re-sent
    assert oracle.fetch_args == [100]
    saved = oracle.saved[-1]
    assert saved["consolidated_through_ts_ms"] == 200
    assert saved["source_turn_count"] == 4     # accumulated
    assert saved["topic"] == "Quantum"         # carried forward
    assert oracle.marked == [200]


async def test_per_turn_summary_rows_are_not_read_as_turns(monkeypatch):
    # Rows stored with MEMORY_TYPE NULL read back as memory_type "turn";
    # per-turn summaries (ROLE system) must still be left out.
    model = FakeModel()
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(100, "What is QKD?", "Quantum key distribution.")
    oracle.turns.append(MemoryEntry(
        message_id="s1", conversation_id=CONV, login_id=LOGIN, role="system",
        content="Earlier conversation summary text.", timestamp_ms=150, memory_type="turn",
    ))

    await consolidate(manager, 100)

    assert "Earlier conversation summary text" not in user_content(model.calls[0])
    assert oracle.saved[-1]["source_turn_count"] == 2
    assert oracle.saved[-1]["consolidated_through_ts_ms"] == 100


async def test_only_summary_rows_after_stored_summary_means_nothing_new(monkeypatch):
    model = FakeModel()
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(100, "hi there", "hello")
    oracle.summary = {"summary": "Old facts.", "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}
    oracle.turns.append(MemoryEntry(
        message_id="s1", conversation_id=CONV, login_id=LOGIN, role="system",
        content="Old facts.", timestamp_ms=150, memory_type="turn",
    ))

    await consolidate(manager, 100)

    assert model.calls == [] and oracle.saved == []
    assert oracle.marked == [100]


async def test_system_prompt_keeps_facts_and_states_limit(monkeypatch):
    model = FakeModel()
    manager, oracle = make_manager(monkeypatch, model, limit=1500)
    oracle.add_turn(100, "hi", "hello")

    await consolidate(manager, 100)

    system = model.calls[0][0][0]["content"]
    assert "1500 characters" in system
    assert "Keep every fact" in system


async def test_long_new_transcript_is_folded_chunk_by_chunk(monkeypatch):
    replies = iter(["After chunk one.", "After chunk two.", "After chunk three."])
    model = FakeModel(lambda m: next(replies))
    manager, oracle = make_manager(monkeypatch, model, chunk=600)
    for i in range(6):
        oracle.add_turn(100 + i, f"question {i} " + "x" * 120, f"answer {i} " + "y" * 120)

    await consolidate(manager, 105)

    assert len(model.calls) == 3
    assert "Current summary:\n(none yet)" in user_content(model.calls[0])
    assert "Current summary:\nAfter chunk one.\n" in user_content(model.calls[1])
    assert "Current summary:\nAfter chunk one. After chunk two.\n" in user_content(model.calls[2])
    assert oracle.saved[-1]["summary_content"] == (
        "After chunk one. After chunk two. After chunk three.")
    assert oracle.saved[-1]["consolidated_through_ts_ms"] == 105


async def test_over_limit_output_is_shortened_then_capped(monkeypatch):
    long_text = "This is a factual sentence about the discussion. " * 80   # ~4000 chars

    def reply(messages):
        if "Shorten" in messages[0]["content"] or "shorten" in messages[0]["content"]:
            return long_text[:2600]        # still too long
        return long_text

    model = FakeModel(reply)
    manager, oracle = make_manager(monkeypatch, model, limit=2000)
    oracle.add_turn(100, "hi", "hello")

    await consolidate(manager, 100)

    assert [site for _, site in model.calls] == ["memory_consolidate", "memory_consolidate_retry"]
    text = oracle.saved[-1]["summary_content"]
    assert len(text) <= 2000
    assert text.endswith(".")              # cut at a sentence end


INTRO = ("The user introduced themselves as an AI developer with four years of experience "
         "who joined the company in September 2026.")


async def test_stored_summary_is_kept_when_the_model_moves_on(monkeypatch):
    # What the local model did: given the summary and new turns on another
    # topic, it answered about the new topic only. The introduction stays.
    model = FakeModel(lambda m: "The user asked about quantum entanglement; the assistant "
                                "explained that entangled particles share one state.")
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(100, "I joined in September 2026", "Noted.")
    oracle.add_turn(200, "quantum entanglement?", "Entangled particles share one state.")
    oracle.summary = {"summary": INTRO, "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    saved = oracle.saved[-1]["summary_content"]
    assert saved.startswith(INTRO + " ")                 # word for word, first
    assert saved.endswith("entangled particles share one state.")
    assert "Write ONLY the text that continues" in model.calls[0][0][0]["content"]


async def test_model_repeating_the_summary_is_not_duplicated(monkeypatch):
    model = FakeModel(lambda m: INTRO + " Then the user asked about string theory.")
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(200, "string theory?", "Tiny vibrating strings.")
    oracle.summary = {"summary": INTRO, "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    assert oracle.saved[-1]["summary_content"] == INTRO + " Then the user asked about string theory."


async def test_model_repeating_only_the_summary_keeps_it_and_moves_on(monkeypatch):
    model = FakeModel(lambda m: INTRO)
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(200, "ok thanks", "You're welcome.")
    oracle.summary = {"summary": INTRO, "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    saved = oracle.saved[-1]
    assert saved["summary_content"] == INTRO
    assert saved["consolidated_through_ts_ms"] == 200 and oracle.marked == [200]


async def test_room_left_under_the_cap_is_what_the_model_is_told(monkeypatch):
    model = FakeModel(lambda m: "More.")
    manager, oracle = make_manager(monkeypatch, model, limit=2000)
    oracle.add_turn(200, "next", "answer")
    oracle.summary = {"summary": "x" * 1000, "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    assert "At most 999 characters" in model.calls[0][0][0]["content"]


def test_cap_summary_text_prefers_sentence_end():
    text = "The first sentence is right here. Second sentence that runs on and on"
    assert MemoryManager._cap_summary_text(text, 45) == "The first sentence is right here."
    # A sentence end before half the limit would lose too much: cut at a word.
    assert MemoryManager._cap_summary_text("Short. " + "word " * 20, 40).startswith("Short. word")
    assert MemoryManager._cap_summary_text("short", 40) == "short"
    words = "word " * 30
    capped = MemoryManager._cap_summary_text(words, 40)
    assert len(capped) <= 40 and not capped.endswith(" ")


async def test_failed_read_of_stored_summary_changes_nothing(monkeypatch):
    model = FakeModel()
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(100, "hi", "hello")
    oracle.fail_read = True

    await consolidate(manager, 100)

    assert model.calls == [] and oracle.saved == [] and oracle.marked == []


@pytest.mark.parametrize("output", ["", "[ERROR] model unavailable", '{"summary": "x"}'])
async def test_unusable_model_output_is_not_saved(monkeypatch, output):
    model = FakeModel(lambda m: output)
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(200, "new", "turn")
    oracle.summary = {"summary": "Old facts.", "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    assert oracle.saved == [] and oracle.marked == []
    assert oracle.summary["summary"] == "Old facts."


async def test_no_new_turns_marks_consolidated_without_model_call(monkeypatch):
    model = FakeModel()
    manager, oracle = make_manager(monkeypatch, model)
    oracle.add_turn(100, "hi", "hello")
    oracle.summary = {"summary": "Old facts.", "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 100)

    assert model.calls == [] and oracle.saved == []
    assert oracle.marked == [100]


async def test_partial_pass_saves_progress_and_clears_backoff(monkeypatch):
    model = FakeModel()
    manager, oracle = make_manager(monkeypatch, model, max_chars=60)
    manager._consolidation_attempts = {CONV: (300, 10**12, 1)}
    oracle.add_turn(100, "first question here", "first answer here")
    oracle.add_turn(200, "second question here", "second answer here")
    oracle.add_turn(300, "third question here", "third answer here")

    await consolidate(manager, 300)

    saved = oracle.saved[-1]
    assert saved["consolidated_through_ts_ms"] == 100     # whole turns only
    assert saved["source_turn_count"] == 2
    assert oracle.marked == [100]   # the real UPDATE ignores it: 100 < last turn
    assert CONV not in manager._consolidation_attempts

    await consolidate(manager, 300)                        # next sweep continues
    assert oracle.fetch_args[-1] == 100
    assert oracle.saved[-1]["consolidated_through_ts_ms"] == 200


async def test_hybrid_reads_stored_summary_from_redis(monkeypatch):
    model = FakeModel(lambda m: "New facts.")
    manager, oracle = make_manager(monkeypatch, model)
    store, redis, summaries, clock = make_store(delay=0)
    from apex_backend.tests.test_conversation_summary_store import rec
    await store.commit(LOGIN, CONV, rec(CONV, "Old facts from Redis.", 100))
    manager.config.conversation_summary_hybrid_enabled = True
    manager._conversation_summary_store = store
    oracle.add_turn(100, "old", "turn")
    oracle.add_turn(200, "new", "turn")

    await consolidate(manager, 200)

    sent = user_content(model.calls[0])
    assert "Current summary:\nOld facts from Redis." in sent
    assert "user: old" not in sent
    stored = await store.get_summary(LOGIN, CONV)
    assert stored["summary"] == "Old facts from Redis. New facts."
    assert stored["consolidated_through_ts_ms"] == 200
    assert oracle.saved == []                              # Redis first


async def test_hybrid_oracle_read_failure_changes_nothing(monkeypatch):
    model = FakeModel()
    manager, oracle = make_manager(monkeypatch, model)
    store, redis, summaries, clock = make_store(delay=0)

    async def broken(login_id, conversation_id):
        raise RuntimeError("ORA-03113")

    summaries.get_conversation_summary_state = broken
    manager.config.conversation_summary_hybrid_enabled = True
    manager._conversation_summary_store = store
    oracle.add_turn(100, "hi", "hello")

    await consolidate(manager, 100)

    assert model.calls == [] and oracle.marked == []


# ---------------------------------------------------------------------------
# Long summaries (memory_conversation_summary_max_chars beyond the model's
# 4096-token context window)

def sentences(prefix, count):
    return " ".join(f"{prefix} fact number {i} is recorded here." for i in range(count))


async def test_model_sees_only_the_latest_part_of_a_long_summary(monkeypatch):
    model = FakeModel(lambda m: "The user asked one more thing.")
    manager, oracle = make_manager(monkeypatch, model, limit=20000)
    stored = sentences("Old", 300)                       # ~11,000 characters
    oracle.add_turn(200, "one more thing", "answer")
    oracle.summary = {"summary": stored, "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    sent = user_content(model.calls[0])
    shown = sent.split("Current summary:\n", 1)[1].split("\n\nNew messages:", 1)[0]
    assert shown.startswith("\u2026 Old fact number") and len(shown) <= 3002
    assert "Old fact number 299 is recorded here." in shown
    assert "Old fact number 0 is recorded here." not in shown
    # The whole stored summary is kept; the new text follows it.
    assert oracle.saved[-1]["summary_content"] == stored + " The user asked one more thing."


async def test_model_repeating_the_shown_tail_is_not_duplicated(monkeypatch):
    stored = sentences("Old", 300)
    tail = MemoryManager._summary_tail(stored, MemoryManager._SUMMARY_CONTEXT_CHARS)
    model = FakeModel(lambda m: tail.lstrip("\u2026 ") + " New fact.")
    manager, oracle = make_manager(monkeypatch, model, limit=20000)
    oracle.add_turn(200, "next", "answer")
    oracle.summary = {"summary": stored, "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    assert oracle.saved[-1]["summary_content"] == stored + " New fact."


async def test_over_limit_summary_is_shortened_piece_by_piece(monkeypatch):
    def reply(messages):
        system = messages[0]["content"]
        if system.startswith("Shorten"):
            piece = messages[1]["content"]
            # Keep the first sentence of the piece: shows which piece it was.
            return piece.split(". ")[0] + ". (condensed)"
        return "The user asked one more thing."

    model = FakeModel(reply)
    manager, oracle = make_manager(monkeypatch, model, limit=20000)
    stored = sentences("Old", 560)                       # ~20,600 characters
    oracle.add_turn(200, "one more thing", "answer")
    oracle.summary = {"summary": stored, "source_turn_count": 2,
                      "consolidated_through_ts_ms": 100}

    await consolidate(manager, 200)

    shorten_calls = [m for m, site in model.calls if site == "memory_consolidate_retry"]
    assert len(shorten_calls) == 5                       # pieces of at most 5000 characters
    assert all(len(m[1]["content"]) <= 5000 for m in shorten_calls)
    saved = oracle.saved[-1]["summary_content"]
    assert saved.startswith("Old fact number 0 is recorded here. (condensed)")   # oldest kept first
    assert saved.count("(condensed)") == 5
    assert len(saved) <= 20000


def test_split_summary_cuts_at_sentence_ends():
    text = sentences("A", 200)
    pieces = MemoryManager._split_summary(text, 1000)
    assert all(len(p) <= 1000 for p in pieces)
    assert all(p.endswith(".") for p in pieces)
    assert " ".join(pieces) == text
