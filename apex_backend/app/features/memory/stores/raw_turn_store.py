"""Raw chat turns for the past-conversation search (search_past_conversations).

The backend writes every completed turn here and to Oracle
EM_MESSAGE_EMBEDDINGS, with the same text and the same TIMESTAMP_MS, at the
end of the turn (MemoryManager.ingest_turn). This copy is separate from the
UI's chat history (conv:{id}:msgs, written by the frontend), so the search
only ever reads what the backend itself stored.

Redis keys (expire redis_conversation_ttl_s after the last turn):
  memturns:{login}:{conversation}   list of JSON {"ts", "user", "assistant"}
  memturns:index:{login}            sorted set: conversation -> last turn ts
  memdeleted:{login}                set of conversations the user deleted (no expiry:
                                    Oracle copies never expire either)

Oracle keeps every turn, so a conversation missing here is read from there.

Keyword matching is plain word matching (no vectors): a keyword matches a
word that starts with it, so "join" finds "joined" and "joining".
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

TURNS_PREFIX = "memturns:"


def turns_key(login_id: str, conversation_id: str) -> str:
    return f"{TURNS_PREFIX}{login_id}:{conversation_id}"


def index_key(login_id: str) -> str:
    return f"{TURNS_PREFIX}index:{login_id}"


def deleted_key(login_id: str) -> str:
    return f"memdeleted:{login_id}"


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


class RawTurnStore:
    """Redis copy of the backend's raw turns. Calls never raise."""

    def __init__(
        self,
        redis_factory: Callable[[], Any],
        ttl_s: int = 864000,
        max_turns_per_conversation: int = 500,
    ) -> None:
        self._redis_factory = redis_factory
        self.ttl_s = max(1, int(ttl_s))
        self.max_turns = max(1, int(max_turns_per_conversation))

    async def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.to_thread(fn, *args)

    # -- writes ---------------------------------------------------------

    def _append_sync(self, login_id: str, conversation_id: str, ts: int,
                     user: str, assistant: str) -> None:
        redis = self._redis_factory()
        key = turns_key(login_id, conversation_id)
        record = json.dumps({"ts": int(ts), "user": user, "assistant": assistant},
                            ensure_ascii=False)
        pipe = redis.pipeline()
        pipe.rpush(key, record)
        pipe.ltrim(key, -self.max_turns, -1)
        pipe.expire(key, self.ttl_s)
        pipe.zadd(index_key(login_id), {conversation_id: int(ts)})
        pipe.expire(index_key(login_id), self.ttl_s)
        pipe.execute()

    async def append(self, login_id: str, conversation_id: str, ts: int,
                     user: str, assistant: str) -> bool:
        """Store one turn. False (and nothing raised) when Redis fails."""
        try:
            await self._run(self._append_sync, login_id, conversation_id, ts,
                            user or "", assistant or "")
            return True
        except Exception:
            return False

    # -- deleted conversations (service/deletion.py) ----------------------

    async def forget(self, login_id: str, conversation_id: str) -> None:
        """Mark a conversation deleted and drop its turns. Raises when Redis fails."""
        def work() -> None:
            pipe = self._redis_factory().pipeline()
            pipe.sadd(deleted_key(login_id), conversation_id)
            pipe.delete(turns_key(login_id, conversation_id))
            pipe.zrem(index_key(login_id), conversation_id)
            pipe.execute()

        await self._run(work)

    async def deleted_conversations(self, login_id: str) -> set:
        """Ids of the conversations the user deleted. Raises when Redis fails."""
        members = await self._run(lambda: self._redis_factory().smembers(deleted_key(login_id)))
        return {_text(m) for m in members or ()}

    # -- reads ----------------------------------------------------------

    def _turns_sync(self, login_id: str, conversation_ids: Sequence[str]) -> Dict[str, List[Dict[str, Any]]]:
        redis = self._redis_factory()
        pipe = redis.pipeline()
        for conversation_id in conversation_ids:
            pipe.lrange(turns_key(login_id, conversation_id), 0, -1)
        found: Dict[str, List[Dict[str, Any]]] = {}
        for conversation_id, rows in zip(conversation_ids, pipe.execute()):
            if not rows:
                continue  # expired, or never stored here
            turns = []
            for row in rows:
                try:
                    data = json.loads(_text(row))
                    turns.append({"conversation_id": conversation_id, "ts": int(data["ts"]),
                                  "user": str(data.get("user") or ""),
                                  "assistant": str(data.get("assistant") or "")})
                except Exception:
                    continue
            found[conversation_id] = turns
        return found

    async def get_turns(self, login_id: str, conversation_ids: Sequence[str]) -> Optional[Dict[str, List[Dict[str, Any]]]]:
        """Turns per conversation held here; None when Redis cannot be read."""
        if not conversation_ids:
            return {}
        try:
            return await self._run(self._turns_sync, login_id, list(conversation_ids))
        except Exception:
            return None

    def _conversations_sync(self, login_id: str, limit: int) -> List[str]:
        redis = self._redis_factory()
        return [_text(c) for c in redis.zrevrange(index_key(login_id), 0, max(0, limit - 1))]

    async def recent_conversations(self, login_id: str, limit: int = 50) -> List[str]:
        """The user's conversations held here, most recent turn first."""
        try:
            return await self._run(self._conversations_sync, login_id, limit)
        except Exception:
            return []


# ---------------------------------------------------------------------------
# Keyword matching
# ---------------------------------------------------------------------------

_STOPWORDS = frozenset("""
a about above after again against all am an and any are as at be because been before
being below between both but by can could did do does doing done down during each few
for from further had has have having he her here hers herself him himself his how i if
in into is it its itself just me more most my myself no nor not now of off on once only
or other our ours ourselves out over own same she should so some such than that the their
theirs them themselves then there these they this those through to too under until up very
was we were what when where which while who whom why will with would you your yours
yourself yourselves also ok okay please thanks thank tell know remember recall told said
say says mention mentioned earlier previous previously past conversation conversations chat
chats talk talked discuss discussed asked ask again last time ever something anything
""".split())

_WORD = re.compile(r"[a-z0-9][a-z0-9+#]*")


def _stem(word: str) -> str:
    for suffix, keep in (("ing", 4), ("ied", 4), ("ed", 4), ("es", 4), ("s", 4)):
        if word.endswith(suffix) and len(word) - len(suffix) >= keep:
            return word[: -len(suffix)] + ("y" if suffix == "ied" else "")
    return word


def extract_keywords(query: str, limit: int = 8) -> List[str]:
    """Search words of a query: lower case, no stop words, endings removed."""
    keywords: List[str] = []
    for word in _WORD.findall((query or "").lower()):
        if word in _STOPWORDS or (len(word) < 3 and not word.isdigit()):
            continue
        stem = _stem(word)
        if stem not in keywords:
            keywords.append(stem)
        if len(keywords) >= limit:
            break
    return keywords


def _pattern(keyword: str) -> "re.Pattern[str]":
    return re.compile(r"(?<![a-z0-9])" + re.escape(keyword), re.IGNORECASE)


def score_turn(turn: Dict[str, Any], keywords: Sequence[str]) -> float:
    """Distinct keywords found in the turn; the user's own words count a bit more."""
    user, assistant = turn.get("user") or "", turn.get("assistant") or ""
    score = 0.0
    for keyword in keywords:
        pattern = _pattern(keyword)
        in_user = bool(pattern.search(user))
        if in_user or pattern.search(assistant):
            score += 1.0 + (0.5 if in_user else 0.0)
    return score


def snippet(text: str, keywords: Sequence[str], size: int) -> str:
    """text, or a window of about size characters around its first keyword."""
    text = " ".join((text or "").split())
    if len(text) <= size:
        return text
    first = min((m.start() for k in keywords for m in [_pattern(k).search(text)] if m),
                default=0)
    start = max(0, min(first - size // 3, len(text) - size))
    piece = text[start:start + size].strip()
    return ("…" if start > 0 else "") + piece + ("…" if start + size < len(text) else "")


def rank(turns: Iterable[Dict[str, Any]], keywords: Sequence[str]) -> List[Dict[str, Any]]:
    """Turns with at least one keyword, best first, then newest first."""
    scored = []
    for turn in turns:
        score = score_turn(turn, keywords)
        if score > 0:
            scored.append({**turn, "score": score})
    scored.sort(key=lambda t: (t["score"], t["ts"]), reverse=True)
    return scored


def format_results(
    query: str,
    hits: Sequence[Dict[str, Any]],
    keywords: Sequence[str],
    current_conversation_id: Optional[str],
    max_chars: int,
) -> str:
    """The text the model reads: each matching turn with its date and source."""
    if not keywords:
        return (f'No search words in "{query}". Search again with the specific words the '
                "user would have used (names, places, products, numbers).")
    if not hits:
        return (f'No earlier messages match "{" ".join(keywords)}". If one more search with '
                "different words also finds nothing, tell the user you could not find it in "
                "your past conversations. Do not guess.")
    blocks: List[str] = []
    used = 0
    for number, hit in enumerate(hits, 1):
        when = datetime.fromtimestamp(hit["ts"] / 1000).strftime("%d %b %Y %H:%M")
        where = ("this conversation" if hit["conversation_id"] == current_conversation_id
                 else "an earlier conversation")
        block = (f"[{number}] {when}, {where}\n"
                 f"User: {snippet(hit['user'], keywords, 400)}\n"
                 f"Assistant: {snippet(hit['assistant'], keywords, 700)}")
        if blocks and used + len(block) > max_chars:
            break
        blocks.append(block)
        used += len(block) + 2
    return (f'{len(blocks)} earlier message(s) found for "{" ".join(keywords)}" '
            "(the user's own words, quoted exactly):\n\n" + "\n\n".join(blocks) +
            "\n\nCheck whether these answer the user's question. If they do, answer from "
            "them and say when it was said. If they do not, search once more with "
            "different words, or tell the user you could not find it. Do not guess.")
