"""Which earlier chats really hold the answer.

An attempt to recall something that failed is stored like any other chat ("what
gold price did I share?" / "I could not find it"). It is closer to the same
question than the chat with the answer, and shown next to that chat it makes the
model pick nothing. Recognising such replies by their wording is not reliable
(measured: half were missed), so instead:

  1. each chat is judged on its own (find_answers), and its answer must be words
     that are in the chat and not merely in the question;
  2. more chats are searched (MAX_CHATS), a second group only when the first has none;
  3. a turn that asked for the past and got nothing is remembered as such
     (FailedAttempts), and its chat is ranked behind the others, never removed.
"""

from __future__ import annotations

import contextvars
import hashlib
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

from app.features.memory.recall.prompt import JUDGE_PROMPT
from app.features.memory.search.historical_context import neutralize_untrusted_text

logger = logging.getLogger(__name__)

CHATS_PER_PASS = 8
MAX_CHATS = 16
MAX_SNIPPETS = 6
MAX_CHOSEN = 5
SUMMARY_HITS, TURN_HITS = 24, 48      # vector hits per query (before: 8 and 12)
WORKERS = 4
SUMMARY_CHARS, SNIPPET_CHARS = 1200, 600


@dataclass
class Recall:
    """What conversation_consent.py needs from outside while the switch is on."""

    # keyword search of the stored messages, for what the vector search does not hold
    by_keywords: Callable[[str], List[Dict[str, Any]]]
    mark_failed: Callable[[str], None]


# --- Words ------------------------------------------------------------------

# "I shared", "did we note", "you gave": with the pronoun, because "share a template" is no recall.
_SAID_BEFORE = re.compile(
    r"\b(i|we|you|u)('ve| have| had)? (\w+ )?(share[ds]?|g[ia]ven?|sen[dt]|provided?|posted?|showed|noted?|saved?|stored?"
    r"|chosen?|chose|picked?|finali[sz]ed?|settled|ask(ed)?|wrote|written|went with|planned)\b"
    r"|\b(other day|yesterday|last time|already|so far|still have)\b"
    r"|\b(bata(ya|yi|ye|i)|bola|boli|bole|kaha|kahi|bheja|bheji|diya tha|di thi|puch[ah]a?|poocha|tha|thi"
    r"|socha|kal|parso[n]?)\b",
    re.IGNORECASE)
# No \b: Python does not treat Devanagari vowel signs as letters.
_HINDI = re.compile("पहले|पिछल|बताया|बताई|याद|कहा था|कही थी|बात हुई|बात की|चर्चा|दिया था|भेजा|पुरान|शेयर किया")


def plain(text: str) -> str:
    return (text or "").replace("\u2019", "'").replace("\u2018", "'")


def refers_to_past(message: str) -> bool:
    """More wordings than conversation_consent.mentions_past; only decides whether to look."""
    return bool(_SAID_BEFORE.search(_GENERAL.sub(" ", plain(message))) or _HINDI.search(message or ""))


# "How do I ...", "can we ...", "give me ...": asked by the user, but not about the user.
_GENERAL = re.compile(
    r"\b(do|does|can|could|should|would|shall|may|must|will) (i|we)\b|\b(give|tell|show|send|help|let|teach) (me|us)\b",
    re.IGNORECASE)
_OWN = re.compile(
    r"\b(i|we|my|our|ours|mine|me|us|i'm|i've|we've|did|maine|humne|mujhe|mera|meri|mere|hamar[aei]|humar[aei]|apn[aei])\b"
    "|मैंने|मेर|हमने|हमार|अपन", re.IGNORECASE)


def about_the_user(message: str) -> bool:
    """Whether a message without a word about the past may still need the user's own past."""
    return bool(_OWN.search(_GENERAL.sub(" ", plain(message))))


def _words(text: str) -> List[str]:
    # \w alone cuts Hindi words at their vowel signs.
    return re.findall(r"[\w\u0900-\u097f]+", re.sub(r"(?<=\d),(?=\d)", "", plain(text).lower()))


def adds_to(found: str, message: str) -> bool:
    """False when every word of found is already in the message: then it is no answer."""
    return bool(set(_words(found)) - set(_words(message)))


# --- One chat at a time -----------------------------------------------------


def _chat_text(record: Dict[str, Any]) -> str:
    summary = str(record.get("excerpt") or record.get("summary") or "")[:SUMMARY_CHARS]
    parts = [summary, *(str(s)[:SNIPPET_CHARS] for s in record.get("snippets") or [])]
    return "\n".join(p for p in parts if p.strip())


def read_answer(reply: str, chat_text: str, message: str) -> Optional[str]:
    """The copied answer, or None when there is none or the model did not copy it."""
    match = re.search(r"(?im)^[\s*]*ANSWER[\s*]*:[\s*]*(.+)$", reply or "")
    found = match.group(1).strip().strip("\"'*") if match else ""
    if not found or re.match(r"none\b", found, re.IGNORECASE) or not adds_to(found, message):
        return None
    # Copies differ in punctuation or skip a word; most words must be there.
    words, known = _words(found), set(_words(chat_text))
    return found if words and sum(w in known for w in words) >= 0.8 * len(words) else None


def _judge(message: str, recent: str, record: Dict[str, Any], chat: Callable[..., str],
           is_failed: Callable[[str], bool]) -> Optional[bool]:
    """True: holds the answer; False: does not; None: the model call failed."""
    text = _chat_text(record)
    user = (f"EARLIER CHAT:\n{neutralize_untrusted_text(text)}\n\n"
            + (f"CURRENT CHAT (only to understand words such as it or there):\n{recent}\n\n" if recent else "")
            + f"NEW MESSAGE from the user:\n{message.strip()[:1500]}")
    try:
        reply = chat([{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": user}],
                     temperature=0.0, max_tokens=60, call_site="past_context_judge")
    except Exception as exc:
        logger.warning("[PAST_CONTEXT] judging a chat failed: %s", type(exc).__name__)
        return None
    if not reply or is_failed(reply):
        return None
    return read_answer(reply, text, message) is not None


def find_answers(
    message: str, history: Sequence[Dict[str, Any]], records: Sequence[Dict[str, Any]],
    chat: Callable[..., str], is_failed: Callable[[str], bool], deep: bool = False,
) -> Optional[List[Dict[str, Any]]]:
    """The records that hold what the message asks for, best match first.

    None when no chat could be judged because every model call failed.
    deep: when the first CHATS_PER_PASS have none, the rest are judged too.
    """
    recent = "\n".join(
        f"{m.get('role')}: {neutralize_untrusted_text(str(m.get('content') or '')[:300])}"
        for m in list(history or [])[-4:])
    records = list(records)[:MAX_CHATS if deep else CHATS_PER_PASS]
    judged = not records
    for start in range(0, len(records), CHATS_PER_PASS):
        group = records[start:start + CHATS_PER_PASS]
        with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="past-chat-judge") as pool:
            # Each call gets its own copy of the turn's context (request id, guardrail labels).
            jobs = [pool.submit(contextvars.copy_context().run, _judge, message, recent, r, chat, is_failed)
                    for r in group]
            verdicts = [job.result() for job in jobs]
        logger.info("[PAST_CONTEXT] judged %d chat(s): %d hold the answer, %d failed",
                    len(group), verdicts.count(True), verdicts.count(None))
        judged = judged or any(v is not None for v in verdicts)
        found = [r for r, verdict in zip(group, verdicts) if verdict]
        if found:
            return found[:MAX_CHOSEN]
    return [] if judged else None


# --- Failed attempts ----------------------------------------------------------


class FailedAttempts:
    """Messages that asked for something from the past and got nothing.

    Redis set per login, hashes only. Losing it only costs ranking quality, so
    no method raises.
    """

    def __init__(self, redis_factory: Callable[[], Any], ttl_s: int):
        self._redis = redis_factory
        self.ttl_s = max(60, int(ttl_s))

    @staticmethod
    def _key(login_id: str) -> str:
        return f"past_ctx:failed_recall:{login_id}"

    @staticmethod
    def mark(conversation_id: str, message: str) -> str:
        text = " ".join((message or "").lower().split())
        return hashlib.sha256(f"{conversation_id}\0{text}".encode("utf-8")).hexdigest()

    def add(self, login_id: str, conversation_id: str, message: str) -> None:
        try:
            r = self._redis()
            r.sadd(self._key(login_id), self.mark(conversation_id, message))
            r.expire(self._key(login_id), self.ttl_s)
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] could not note a failed recall: %s", type(exc).__name__)

    def all(self, login_id: str) -> Set[str]:
        try:
            return {m.decode() if isinstance(m, bytes) else str(m)
                    for m in self._redis().smembers(self._key(login_id)) or ()}
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] failed recalls unknown: %s", type(exc).__name__)
            return set()


def rank_hits(hits: Sequence[Dict[str, Any]], failed: Set[str]) -> List[Dict[str, Any]]:
    """Best hits first, those of chats that only hold failed attempts last.

    A chat counts as such when every message of the user that was found in it is
    a noted failed attempt.
    """
    ordered = sorted(hits, key=lambda h: h.get("similarity_score") or 0.0, reverse=True)
    if not failed:
        return ordered
    bad: Set[str] = set()
    good: Set[str] = set()
    for hit in ordered:
        if hit.get("role") == "user" and hit.get("memory_type") != "episodic_summary":
            noted = FailedAttempts.mark(hit.get("conversation_id") or "", hit.get("content") or "") in failed
            (bad if noted else good).add(hit.get("conversation_id"))
    only_failed = bad - good
    return sorted(ordered, key=lambda h: h.get("conversation_id") in only_failed)   # stable


def keyword_records(turns: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Matching stored turns grouped by chat, as records without a similarity."""
    chats: Dict[str, Dict[str, Any]] = {}
    for turn in turns:
        chat = chats.setdefault(turn["conversation_id"], {
            "conversation_id": turn["conversation_id"], "summary": "", "topic": "", "snippets": [],
            "score": None, "activity_ms": turn.get("ts") or 0})
        for role in ("user", "assistant"):
            text = str(turn.get(role) or "").strip()
            if text and text not in chat["snippets"] and len(chat["snippets"]) < MAX_SNIPPETS:
                chat["snippets"].append(text)
    return list(chats.values())[:MAX_CHATS]
