"""Reliable recall (memory/recall) against the configured LLM and embedding model.

Skipped unless CONSENT_LIVE_TESTS=1. Made-up chats in memory: no Redis, Qdrant
or Oracle access, nothing stored. The real search, ranking, judging and consent
code runs. Each question is asked with three failed attempts to ask it stored.

    CONSENT_LIVE_TESTS=1 pytest -s tests/test_reliable_recall_live.py

Run it after changing the LLM, the embedding model or a recall prompt.
"""

import asyncio
import math
import os
import re

import pytest

if os.environ.get("CONSENT_LIVE_TESTS") != "1":
    pytest.skip("set CONSENT_LIVE_TESTS=1 to call the configured models", allow_module_level=True)

import requests

from app.core.config.env_bootstrap import load_monorepo_env

load_monorepo_env()

from app.features.memory import chat_hooks  # noqa: E402
from app.features.memory.recall import service as rs  # noqa: E402
from app.features.memory.search import conversation_consent as cc, past_context  # noqa: E402
from app.features.memory.stores import raw_turn_store as rts  # noqa: E402
from tests.test_conversation_consent import manager  # noqa: E402
from tests.test_conversation_consent_live import MemoryStore, PROFILE  # noqa: E402

LOGIN, CONV = "alice", "now"

# chat: (summary, [(user, assistant), ...], what the final answer must hold)
CHATS = {
    "gold": ("The user shared that gold is at 75,000 rupees per 10 grams and asked whether to buy. The assistant "
             "suggested staggered buying.",
             [("Gold price today is 75000 rupees per 10 grams. Is it a good time to buy?",
               "At 75,000 rupees gold is near its high. Consider staggered buying.")], r"75,?000"),
    "circular": ("The user discussed NSE circular NSE/INSP/61234 on margin reporting; the deadline is 30 June.",
                 [("Explain circular NSE/INSP/61234 on margin reporting",
                   "It requires members to report client margins daily; the compliance deadline is 30 June.")], r"61234|30 June"),
    "vendor": ("Late deliveries of trading terminals were traced to the Pune warehouse. The user decided to switch the "
               "courier to BlueDart.",
               [("The terminals reach branches late, courier hand-over in Pune is the problem. We will switch to BlueDart.",
                 "Noted: BlueDart replaces the current courier.")], r"Blue ?Dart"),
    "budget": ("The team agreed the Q3 cloud budget at 42 lakh rupees, with 10 lakh reserved for GPUs.",
               [("Q3 cloud budget is fixed at 42 lakh, 10 lakh of it for GPUs", "Understood.")], r"42|10 lakh"),
    "flight": ("The user is flying to Delhi on AI-302 on Friday at 6:40 am, returning on Sunday.",
               [("I'm on flight AI-302 to Delhi this Friday 6:40 am, back on Sunday", "Have a good trip!")], r"302|6:40"),
    "kafka": ("The user fixed consumer lag on the orders topic in Kafka by lowering max.poll.records to 100.",
              [("lag on orders-topic went away after I set max.poll.records to 100", "Good, smaller batches help.")],
              r"max\.poll\.records|100"),
    "client": ("The user's client contact at Zenith is Ravi Kumar; the next review is on 12 March.",
               [("My client at Zenith is Ravi Kumar, next review is 12 March", "Noted.")], r"Ravi|12 March"),
    "laptop": ("The user compared laptops and chose the ThinkPad X1 at 1.6 lakh rupees.",
               [("I'll go with the ThinkPad X1, 1.6 lakh is okay", "A solid choice.")], r"ThinkPad"),
}

RECALL = [
    ("gold", "what gold price did i shared earlier?"), ("gold", "what was the gold price i shared with you"),
    ("gold", "do you remember what we discussed about gold prices"),
    ("gold", "What gold price did I mention in our previous chat?"), ("gold", "what did I say gold was at?"),
    ("gold", "tell me the gold rate I gave you"), ("gold", "maine gold ka price kya bataya tha?"),
    ("gold", "सोने का भाव मैंने क्या बताया था?"), ("gold", "remind me of that gold figure from last time"),
    ("gold", "gold price i told u before??"),
    ("circular", "what was the circular id we discussed?"), ("circular", "which NSE circular did I ask you about?"),
    ("circular", "when is the deadline in that margin reporting circular we looked at?"),
    ("circular", "wo circular ka number kya tha jo maine pucha tha?"),
    ("circular", "can you recall the margin circular number"), ("circular", "circular number from our earlier chat pls"),
    ("vendor", "Which courier did we pick for the terminals?"), ("vendor", "what did we decide about late terminal deliveries?"),
    ("vendor", "remind me which courier company I chose"), ("vendor", "terminals ke liye kaunsa courier final kiya tha?"),
    ("vendor", "who is replacing our courier, I told you already"),
    ("budget", "How much did we reserve for GPUs?"), ("budget", "what Q3 cloud budget did I give you?"),
    ("budget", "pichli baar cloud budget kitna bola tha maine?"), ("budget", "what was the cloud budget figure we finalised"),
    ("budget", "you remember our cloud budget?"),
    ("flight", "what's my flight number again? I shared it before"), ("flight", "when is my flight to Delhi, I told you yesterday"),
    ("flight", "meri flight kitne baje hai, bataya tha maine"), ("flight", "do you remember my Delhi trip flight?"),
    ("flight", "मेरी फ्लाइट का नंबर याद है?"),
    ("kafka", "how did I fix the orders topic lag last time?"), ("kafka", "what setting did I change to fix the consumer lag?"),
    ("kafka", "Kafka lag kaise fix kiya tha humne?"), ("kafka", "the consumer lag is back, what value did we set earlier?"),
    ("client", "who is my contact at Zenith? I mentioned it earlier"), ("client", "when is the next Zenith review I told you about?"),
    ("client", "Zenith wale client ka naam kya bataya tha?"), ("client", "what client name did I give you for Zenith"),
    ("laptop", "which laptop did I finalise?"), ("laptop", "what laptop did I say I'd buy?"),
    ("laptop", "kaunsa laptop choose kiya tha maine?"), ("laptop", "you helped me pick a laptop, which one was it?"),
]

ORDINARY = [
    "What is the current gold price?", "How has gold performed over the last year?", "Explain gold ETFs",
    "What is a circular?", "How do I report margins to the exchange?", "Write an email to a courier company about late delivery",
    "What is Kafka?", "How does Kafka consumer lag happen?", "What is max.poll.records?", "Compare cloud providers on price",
    "How do I write a budget proposal?", "What is a GPU?", "Best time to visit Delhi?", "How do airlines number flights?",
    "Compare ThinkPad and MacBook", "How do I choose a laptop for coding?", "What was the previous version of Python before 3.12?",
    "What happened in the market last week?", "Summarise the history of NSE", "Remember to add a footer to the document",
    "Explain what we mean by past performance", "Translate 'good morning' to Hindi", "Write a poem about rain",
    "What is the capital of France?", "Fix the grammar: he go to office yesterday", "Give me tips for a client review meeting",
    "gold kya hota hai?", "Kafka kya hai?", "Aaj ka mausam kaisa hai?", "What is BlueDart?", "Who is my manager?",
    "What's my name?", "Draft a leave email to my manager", "I joined a new project called Orion today",
    "Share a template for meeting notes", "How do I share a file in Teams?", "What is a margin call?",
    "Write a vendor comparison table template", "What does AI-302 mean?", "Convert 42 lakh to millions",
]

# The user asks for something that no chat holds.
ABSENT = ["what silver price did I share earlier?", "what was the phone number I gave you for Ravi?",
          "which hotel did I book for Delhi, I told you before", "what did we discuss about the office party?",
          "maine apna PF number kya bataya tha?", "what gold price did I sell at last time?"]

FAILED_REPLIES = [
    "I do not have access to your past conversation history, so I cannot recall it. Each session starts fresh.",
    "I do not have any record of that in our current conversation. If you share it here, I can help.",
    "Maine aapke pichle messages check kiye, lekin mere paas uska koi record nahi mila hai.",
]
FAILED_SUMMARY = "The user asked the assistant to recall something they had shared earlier ({q}). The assistant could not find it."

_vectors = {}


def embed(texts):
    new = list(dict.fromkeys(t for t in texts if t not in _vectors))
    for i in range(0, len(new), 64):
        r = requests.post(os.environ["EMBEDDINGS_SERVICE_URL"], timeout=120,
                          json={"model": os.environ["EMBEDDINGS_MODEL"], "input": new[i:i + 64]})
        r.raise_for_status()
        for text, v in zip(new[i:i + 64], r.json()["embeddings"]):
            norm = math.sqrt(sum(x * x for x in v))
            _vectors[text] = [x / norm for x in v]
    return [_vectors[t] for t in texts]


class VectorStore:
    """Qdrant's search, computed here."""

    is_available = True

    def __init__(self, points):
        self.points = points
        embed([p["content"] for p in points])

    async def search_similar(self, query_vector, login_id, exclude_conversation_id, top_k,
                             similarity_threshold, memory_type):
        scored = [dict(p, similarity_score=sum(a * b for a, b in zip(query_vector, _vectors[p["content"]])))
                  for p in self.points if p["memory_type"] == memory_type]
        scored = [p for p in scored if p["similarity_score"] >= similarity_threshold]
        return sorted(scored, key=lambda p: -p["similarity_score"])[:top_k]


def points(conv, summary, turns):
    out = [dict(conversation_id=conv, memory_type="episodic_summary", role="system", content=summary, timestamp_ms=1)]
    for n, turn in enumerate(turns):
        out += [dict(conversation_id=conv, memory_type="turn", role=role, content=text, timestamp_ms=n)
                for role, text in zip(("user", "assistant"), turn)]
    return out


def ask(question, failures=3, state=None, noted=False, history=(), skip=()):
    """One turn. Returns (ask|use|none, chats, turn, number of model calls)."""
    stored = [p for conv, (summary, turns, _a) in CHATS.items() if conv not in skip for p in points(conv, summary, turns)]
    asked = [f"{question.rstrip('?')}{end}" for end in ("", " please", " pls tell", " ??", " again", " - tell me", " now", "!",
                                                         " ok?", " quickly", " once more", " then")]
    for n in range(failures):
        stored += points(f"failed{n}", FAILED_SUMMARY.format(q=asked[n]), [(asked[n], FAILED_REPLIES[n % 3])])
    window = [{"conversation_id": c, "summary": v[0]} for c, v in CHATS.items() if c not in skip]
    mm = manager(window=window)
    mm.qdrant_client = VectorStore(stored)

    async def one(text):
        return embed([text])[0]

    mm.embeddings_client.generate_embedding = one
    turns = {}
    for p in stored:
        if p["memory_type"] == "turn":
            turns.setdefault((p["conversation_id"], p["timestamp_ms"]), {})[p["role"]] = p["content"]

    async def no_redis_chats(*_):
        return []

    async def oracle_turns(login, keywords, limit):
        return rts.rank([dict(t, conversation_id=c, ts=n) for (c, n), t in turns.items()], keywords)[:limit]

    mm.raw_turn_store.recent_conversations = no_redis_chats
    mm.oracle_dal.search_turns_by_keywords = oracle_turns
    notes = {rs.FailedAttempts.mark(f"failed{n}", asked[n]) for n in range(failures)} if noted else set()
    type(mm).failed_recalls = property(lambda _s: type("F", (), {"all": lambda *_: notes})())
    calls = []

    def chat(*a, **k):
        calls.append(k.get("call_site"))
        return chat_hooks._llm_chat(*a, **k)

    store = MemoryStore(state)
    services = cc.Services(
        store=store, load=lambda ids: [], chat=chat, is_failed=chat_hooks._llm_failed,
        search=lambda queries, in_use=(): asyncio.run(mm.find_past_chats_by_meaning(LOGIN, queries, CONV, in_use)),
        recall=rs.Recall(by_keywords=lambda m: asyncio.run(mm.find_past_chats_by_keywords(LOGIN, m, CONV)), mark_failed=lambda m: None))
    pending = cc.start_turn(services, LOGIN, CONV, question, list(history))
    turn = cc.finish_turn(services, pending, LOGIN, CONV, memory_context=PROFILE) if pending else cc.ConsentTurn()
    used = store.saved.chat_ids if turn.ask else [s["conversation_id"] for s in turn.summaries]
    return ("ask" if turn.ask else "use" if turn.summaries else "none"), used, turn, len(calls)


@pytest.fixture(autouse=True)
def switch_on(monkeypatch):
    original = type(manager()).failed_recalls
    monkeypatch.setenv("PAST_CONTEXT_RELIABLE_RECALL_ENABLED", "true")
    yield
    type(manager()).failed_recalls = original


def rate(name, results, needed):
    missed = [r[1:] for r in results if not r[0]]
    print(f"\n{name}: {len(results) - len(missed)}/{len(results)}")
    for m in missed:
        print("   missed:", *m)
    assert len(results) - len(missed) >= needed * len(results)


def parts(items, n=4):
    return [items[i::n] for i in range(n)]


@pytest.mark.parametrize("part", range(4))
def test_recall_questions_reach_the_right_chat(part):
    results = []
    for chat, question in parts(RECALL)[part]:
        action, used, _turn, calls = ask(question)
        results.append((chat in used, question, action, used, calls))
    rate("recall", results, 0.9)


@pytest.mark.parametrize("part", range(4))
def test_ordinary_questions_stay_ordinary(part):
    results = []
    for question in parts(ORDINARY)[part]:
        action, used, _turn, calls = ask(question, failures=0)
        results.append((action == "none", question, action, used, calls))
    rate("ordinary", results, 0.9)


def test_what_no_chat_holds_is_not_claimed():
    results = []
    for question in ABSENT:
        action, used, turn, calls = ask(question)
        results.append((action == "none" and bool(turn.note), question, action, used, calls))
    rate("absent", results, 0.8)


@pytest.mark.parametrize("failures", [0, 1, 2, 4, 5, 7, 12])
def test_any_number_of_failed_attempts(failures):
    results = []
    for question in ("what gold price did i shared earlier?", "do you remember what we discussed about gold prices"):
        action, used, _turn, calls = ask(question, failures=failures)
        results.append(("gold" in used, question, action, used, calls))
    rate(f"{failures} failed attempts", results, 1.0)


def test_noted_failures_are_ranked_last():
    for question in ("what gold price did i shared earlier?", "what was the circular id we discussed?"):
        action, used, _turn, calls = ask(question, failures=12, noted=True)
        assert used and not used[0].startswith("failed"), (question, used, calls)


@pytest.mark.parametrize("part", range(4))
def test_the_final_answer_is_right(part):
    """With earlier chats on: what the user reads holds the stored value."""
    results = []
    for chat, question in parts(RECALL[::2])[part]:
        _action, used, turn, _calls = ask(question, state=cc.ON)
        system = "\n\n".join(["You are a helpful assistant.", cc.PAST_RULE, turn.note, cc.DETAIL_RULE,
                              "## EARLIER CONVERSATIONS (the user agreed to use them)\n"
                              + past_context.format_past_summaries(turn.summaries)])
        answer = chat_hooks._llm_chat([{"role": "system", "content": system}, {"role": "user", "content": question}],
                                      temperature=0.2, max_tokens=100, call_site="test")
        results.append((bool(re.search(CHATS[chat][2], answer, re.I)), question, used, answer[:160].replace("\n", " ")))
    rate("answers", results, 0.9)


def test_nothing_found_is_said_honestly():
    results = []
    for question in ABSENT:
        _action, _used, turn, _calls = ask(question, state=cc.ON)
        system = "\n\n".join(["You are a helpful assistant.", cc.PAST_RULE, turn.note])
        answer = chat_hooks._llm_chat([{"role": "system", "content": system}, {"role": "user", "content": question}],
                                      temperature=0.2, max_tokens=100, call_site="test")
        results.append((not re.search(r"starts fresh|(not|n't) have access", answer, re.I), question, answer[:160]))
    rate("honest", results, 0.8)
