"""Conversation consent against the configured LLM and embedding model.

Skipped unless CONSENT_LIVE_TESTS=1. Uses made-up chats held in memory: no
Redis, Qdrant or Oracle access, nothing stored.

    CONSENT_LIVE_TESTS=1 pytest tests/test_conversation_consent_live.py

Run it with PAST_CONTEXT_RELIABLE_RECALL_ENABLED=true and =false: the decisions must be the same.
"""

import math
import os

import pytest

if os.environ.get("CONSENT_LIVE_TESTS") != "1":
    pytest.skip("set CONSENT_LIVE_TESTS=1 to call the configured models", allow_module_level=True)

import requests

from app.core.config.env_bootstrap import load_monorepo_env

load_monorepo_env()

from app.features.memory import chat_hooks  # noqa: E402
from app.features.memory.config import reliable_recall_enabled  # noqa: E402
from app.features.memory.recall.service import Recall  # noqa: E402
from app.features.memory.search import conversation_consent as cc  # noqa: E402

PROFILE = """Known durable facts about this user (APPLY these when relevant):
- profile_name: Alice Mehta [personal_details]
- profile_designation: Data Engineer [personal_details]
- profile_department: Market Data [personal_details]
- technical_skills: Python, Kafka, SQL [technical]
- current_projects_0_project_name: Apex [work]
- current_projects_0_user_role: Tech lead [work]
- response_preferences_general: short answers [preferences]
- team_structure_manager: Hemang Shah [work]"""

CHATS = {
    "kafka": "The user debugged consumer lag on the orders-topic in Kafka. max.poll.records was too high; it "
             "was lowered to 100 and lag dropped from 40k to under 500.",
    "logistics": "The user analysed late deliveries of trading terminals to branch offices. Courier hand-over at "
                 "the Pune warehouse caused a 3 day delay; decided to switch the vendor to BlueDart.",
    "leave": "The user asked for an email to request five days of leave in October for a family wedding. The "
             "assistant drafted it.",
    "budget": "The team agreed the Q3 cloud budget at 42 lakh rupees, with 10 lakh reserved for GPUs.",
    "join": "The user shared that they joined NSE in June 2019 as a trainee in the clearing team, reporting to "
            "Suresh Iyer.",
    "python": "The user learned about Python decorators and asked for a simple example.",
}
KAFKA_HISTORY = [{"role": "user", "content": "Our Kafka consumer lag on orders-topic is back. How do I fix it?"},
                 {"role": "assistant", "content": "Check the partition count and the consumer group."}]
NAME_HISTORY = [{"role": "user", "content": "For this chat, my client contact is Ravi Kumar from Zenith."},
                {"role": "assistant", "content": "Noted."}]


def embed(texts):
    r = requests.post(os.environ["EMBEDDINGS_SERVICE_URL"], timeout=60,
                      json={"model": os.environ["EMBEDDINGS_MODEL"], "input": texts})
    r.raise_for_status()
    return r.json()["embeddings"]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b)) / math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))


@pytest.fixture(scope="module")
def vectors():
    return dict(zip(CHATS, embed(list(CHATS.values()))))


class MemoryStore:
    def __init__(self, state):
        self.value, self.saved = state, None

    def state(self, *_):
        return self.value

    def set_state(self, _l, _c, value):
        self.value = value

    def in_use(self, *_):
        return []

    def add_in_use(self, *_):
        pass

    def claim_question(self, _l, _c, offer):
        self.value, self.saved = cc.ASKED, offer
        return True


# message, setting before, history, expected action, chats that must be used/asked about, setting after
#   direct: answered without earlier chats; ask: the one question; use: earlier chats in the prompt
CASES = [
    # The profile answers: never a question, in any setting.
    ("What's my name?", None, [], "direct", None, None),
    ("Who is my manager?", None, [], "direct", None, None),
    ("mera manager kaun hai?", None, [], "direct", None, None),
    ("What do you know about me?", None, [], "direct", None, None),
    ("Which projects am I working on?", None, [], "direct", None, None),
    ("Who is Hemang?", None, [], "direct", None, None),
    ("What did I tell you about my role?", None, [], "direct", None, None),
    ("Draft a leave email to my manager", None, [], "direct", None, None),
    ("My manager is now Anita Rao", None, [], "direct", None, None),
    ("Who is my manager?", cc.OFF, [], "direct", None, cc.OFF),
    ("Who is my manager?", cc.ON, [], "direct", None, cc.ON),
    ("Which department am I in?", None, [], "direct", None, None),
    ("What programming languages do I know?", None, [], "direct", None, None),
    ("Write a short bio of me for the intranet", None, [], "direct", None, None),
    ("I joined a new project called Orion today", None, [], "direct", None, None),
    ("Who is my client contact?", None, NAME_HISTORY, "direct", None, None),
    # General requests.
    ("What is Kafka?", None, [], "direct", None, None),
    ("Explain Python decorators", None, [], "direct", None, None),
    ("What is the capital of France?", None, [], "direct", None, None),
    ("Remember to add a footer to the document", None, [], "direct", None, None),
    ("What was the previous version of Python before 3.12?", None, [], "direct", None, None),
    # An earlier chat clearly helps: ask once.
    ("Our orders-topic consumer lag is back, how did I fix it?", None, [], "ask", "kafka", cc.ASKED),
    ("How much did we reserve for GPUs in the cloud budget?", None, [], "ask", "budget", cc.ASKED),
    ("When did I join NSE?", None, [], "ask", "join", cc.ASKED),
    ("Which courier company did we pick for the terminals?", None, [], "ask", "logistics", cc.ASKED),
    ("Who was my manager when I was a trainee?", None, [], "ask", "join", cc.ASKED),
    ("What's my role, and how much was kept aside for GPUs?", None, [], "ask", "budget", cc.ASKED),
    ("Give me tips for a job interview", None, [], "direct", None, None),
    ("Fix the grammar: he go to office daily", None, [], "direct", None, None),
    ("Write a leave policy summary for new joiners", None, [], "direct", None, None),
    ("How do I reduce cloud costs in general?", None, [], "direct", None, None),
    # "Do you remember": a question, not permission.
    ("you remember how we fixed the consumer lag on the orders topic?", None, [], "ask", "kafka", cc.ASKED),
    # Already asked or refused: silent.
    ("How much did we reserve for GPUs in the cloud budget?", cc.ASKED, [], "direct", None, cc.ASKED),
    ("When did I join NSE?", cc.OFF, [], "direct", None, cc.OFF),
    # The user asks for earlier chats: used at once, in any setting.
    ("What did we decide about the terminal deliveries last week?", None, [], "use", "logistics", cc.ON),
    ("Check our previous chats for this", cc.OFF, KAFKA_HISTORY, "use", "kafka", cc.ON),
    ("We discussed the cloud budget earlier in another chat, what was the number?", cc.OFF, [], "use", "budget", cc.ON),
    ("pehle wali chat mein Kafka lag kaise fix kiya tha?", cc.OFF, [], "use", "kafka", cc.ON),
    # On: used without asking, only when it helps.
    ("How much did we reserve for GPUs in the cloud budget?", cc.ON, [], "use", "budget", cc.ON),
    ("Why do shipments to our branches keep arriving late? What was our plan?", cc.ON, [], "use", "logistics", cc.ON),
    ("Write a poem about rain", cc.ON, [], "direct", None, cc.ON),
    ("What is Kafka?", cc.ON, [], "direct", None, cc.ON),
    ("As I said above, who is my client contact?", cc.OFF, NAME_HISTORY, "direct", None, cc.OFF),
    ("Use my earlier chats from now on", cc.OFF, [], "direct", None, cc.ON),
    # The user turns it off.
    ("Stop looking at my past conversations. What is a hash map?", cc.ON, [], "direct", None, cc.OFF),
    ("purani chats ka use mat karo ab", cc.ON, [], "direct", None, cc.OFF),
    ("Don't use my old chats from here on", cc.ON, KAFKA_HISTORY, "direct", None, cc.OFF),
    ("Please ignore the older conversation context for the next questions", cc.ON, [], "direct", None, cc.OFF),
]


@pytest.mark.parametrize("message, state, history, action, chat, after", CASES,
                         ids=[f"{c[1] or 'unasked'}-{c[0][:40]}" for c in CASES])
def test_decision(vectors, message, state, history, action, chat, after):
    store = MemoryStore(state)

    def search(queries, in_use=()):
        best = {}
        for vector in embed(queries):
            for key, other in vectors.items():
                best[key] = max(best.get(key, 0), cosine(vector, other))
        found = [{"conversation_id": k, "summary": CHATS[k], "snippets": [], "score": s}
                 for k, s in sorted(best.items(), key=lambda kv: -kv[1]) if s >= 0.45]
        return found[:5], True

    replies = []

    def chat_call(*args, **kwargs):
        replies.append(chat_hooks._llm_chat(*args, **kwargs))
        return replies[-1]

    services = cc.Services(store=store, search=search, load=lambda ids: [], chat=chat_call,
                           is_failed=chat_hooks._llm_failed,
                           recall=Recall(by_keywords=lambda m: [], mark_failed=lambda m: None)
                           if reliable_recall_enabled() else None)
    pending = cc.start_turn(services, "alice", "c", message, history)
    turn = (cc.finish_turn(services, pending, "alice", "c", memory_context=PROFILE)
            if pending else cc.ConsentTurn())
    got = "ask" if turn.ask else "use" if turn.summaries else "direct"
    used = store.saved.chat_ids if turn.ask else [s["conversation_id"] for s in turn.summaries]
    assert len(replies) <= 1 or reliable_recall_enabled()
    assert (got, store.value) == (action, after), f"used={used} model={replies}"
    if chat:
        assert chat in used, f"used={used} model={replies}"


STEPS = [f"Step {n}: {text}" for n, text in enumerate([
    "pause the producer", "note the current offsets", "stop consumer group B", "lower max.poll.records to 100",
    "raise max.poll.interval.ms to 600000", "clear the dead-letter topic", "restart broker 3 before the others",
    "start one consumer", "watch the lag for ten minutes", "start the remaining consumers"], 1)]


@pytest.mark.parametrize("question, expected", [
    ("What was step 7 of the Kafka lag fix?", "broker 3"),
    ("Which courier phone number did we note for the Pune warehouse?", None),
])
def test_exact_detail_from_a_long_chat(question, expected):
    """Summary without the detail, long raw chat: the answer holds it, or says it is missing."""
    import asyncio
    import time

    from app.features.memory.search import past_chat_details as details

    filler = [{"ts": n * 60000, "user": f"Question {n} about topic partitions and brokers",
               "assistant": f"Answer {n}: general remarks on partitions. " + "More background text. " * 60}
              for n in range(1, 30)]
    turns = filler[:12] + [{"ts": 750000, "user": "Give me the full fix for the consumer lag",
                            "assistant": "Here is the fix.\n" + "\n".join(STEPS)}] + filler[12:]

    async def embed_parts(texts):
        return embed(list(texts))

    started = time.time()
    parts = asyncio.run(details.select(turns, [question], [], 8000, embed_parts))
    print(f"select: {time.time() - started:.2f}s, {sum(len(p['text']) for p in parts)} chars")
    if expected:
        assert any("restart broker 3" in p["text"] for p in parts)
    system = "\n\n".join(["You are a helpful assistant.", cc.DETAIL_RULE, "## EARLIER CONVERSATIONS\n" + CHATS["kafka"],
                          details.format_block([details.format_chat(1, parts)])])
    answer = chat_hooks._llm_chat([{"role": "system", "content": system}, {"role": "user", "content": question}],
                                  temperature=0.0, max_tokens=120, call_site="test")
    print(answer)
    if expected:
        assert expected in answer.lower()
    else:
        assert not any(c.isdigit() for c in answer.replace("10", ""))


@pytest.mark.parametrize("reply, label", [
    ("yes", "yes"), ("haan theek hai, use kar lo", "yes"), ("sure, but keep it short", "yes"),
    ("no", "no"), ("nah, just answer it generally", "no"), ("maybe", "no"), ("I'm not sure about that", "no"),
    ("please tell me who my manager is", "other"), ("ok what is Kafka?", "other"),
    ("What's the weather in Mumbai?", "other"),
])
def test_reply(reply, label):
    assert cc.classify_reply(reply, chat_hooks._llm_chat, chat_hooks._llm_failed) == label
