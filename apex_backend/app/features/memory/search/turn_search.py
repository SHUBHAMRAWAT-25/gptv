"""Past-conversation search for one chat turn (search_past_conversations).

chat.memory_integration binds a searcher for the turn only when the request has a
verified identity (profile_access, the same check that gates the user
profile), is not a temporary chat, and the user agreed to use their earlier
conversations (past_context.py). The searcher is already tied to that
login and conversation: the model supplies only the search words, so it can
never read another user's messages. Unbound, the tool is not offered.
When the user agreed to a search offer, the binding carries its words
(agreed_words) and direct chat searches for them without a decision call.

A context variable keeps the binding to the thread (and copied contexts)
that runs this turn.
"""

from __future__ import annotations

import contextvars
import logging
import re
from typing import Callable, Optional, Tuple

logger = logging.getLogger(__name__)

TOOL_NAME = "search_past_conversations"

# Direct chat has no tool protocol. A short decision call (DECISION_PROMPT)
# says whether to search before answering; after reading the results the
# model may ask for one more search with the marker line, which is never
# shown to the user (see libs.agent.core.run_direct_chat).
DIRECT_CHAT_MARKER = "SEARCH_PAST_CONVERSATIONS:"
MAX_SEARCHES = 2

TOOL_DESCRIPTION = (
    "Search the user's own earlier chat messages by keywords (this conversation first, "
    "then older ones). Use it ONLY when the user asks about something they told you or "
    "discussed before and the LONG-TERM MEMORY CONTEXT does not contain the answer. "
    "Read the results and check that they really answer the question; if not, search "
    "once more with different words, then say you could not find it. Never guess."
)

# Tested against the local model: inside the full chat prompt it rarely chose
# to search; as its own one-line decision it chose correctly.
DECISION_PROMPT = (
    "You decide whether the assistant must search the user's past conversations before "
    "answering the user's latest message.\n"
    "Step 1: if the memory context already contains the answer, reply ANSWER.\n"
    "Step 2: otherwise, search when the message asks about the user themselves or about "
    "something they told the assistant before (their job, company, experience, dates, "
    "people they know, decisions, preferences, earlier discussions).\n"
    "Never search for general knowledge, coding, writing, files or new tasks.\n"
    "Reply with exactly one line:\n"
    "SEARCH: <2-5 words the user would have used when they said it>\n"
    "or\n"
    "ANSWER"
)
DECISION_MEMORY_CHARS = 6000   # memory context shown to the decision call

# Only messages that refer to the user or to earlier talk get the decision
# call; the rest ("what is the capital of France?") cost nothing extra.
_ABOUT_USER = re.compile(
    r"\b(i|i'm|im|i've|i'd|i'll|me|my|mine|myself|we|we've|our|ours|us)\b"
    r"|remember|recall|told|mentioned|said|discussed|earlier|last time",
    re.IGNORECASE,
)


def mentions_user(message: str) -> bool:
    """True when the message may ask about the user or an earlier conversation."""
    return bool(_ABOUT_USER.search(message or ""))


def decision_words(reply: str) -> Optional[str]:
    """Search words from a decision reply ("SEARCH: ..."), else None (answer)."""
    line = (reply or "").strip().splitlines()[0].strip() if (reply or "").strip() else ""
    if not line.upper().startswith("SEARCH:"):
        return None
    words = line[len("SEARCH:"):].strip().strip("\"'<>")
    return words or None


def memory_for_decision(intent_system: Optional[str]) -> str:
    """The memory block of the system instructions, shortened for the decision call."""
    text = intent_system or ""
    start = text.find("## LONG-TERM MEMORY CONTEXT")
    return text[start:][:DECISION_MEMORY_CHARS] if start >= 0 else ""


_binding: "contextvars.ContextVar[Optional[Tuple[Callable[[str], str], Optional[str]]]]" = (
    contextvars.ContextVar("apex_past_conversation_searcher", default=None)
)


def bind(
    searcher: Optional[Callable[[str], str]], agreed_words: Optional[str] = None
) -> "contextvars.Token":
    """Make the search available for this turn (None: not available)."""
    return _binding.set((searcher, (agreed_words or "").strip() or None) if searcher else None)


def unbind(token: "contextvars.Token") -> None:
    try:
        _binding.reset(token)
    except Exception:
        _binding.set(None)


def available() -> bool:
    return _binding.get() is not None


def agreed_words() -> Optional[str]:
    """Search words of the offer the user agreed to this turn, if any."""
    binding = _binding.get()
    return binding[1] if binding else None


def search(query: str) -> str:
    """Run the bound search; a short explanation when it is not available or fails."""
    binding = _binding.get()
    searcher = binding[0] if binding else None
    if searcher is None:
        return "[ERROR] Searching past conversations is not available for this request."
    query = (query or "").strip()
    if not query:
        return "[ERROR] Give the words to search for."
    try:
        return searcher(query)
    except Exception as exc:
        logger.warning("[RAW_TURNS] search failed: %s", exc)
        return ("Searching past conversations failed this time. Tell the user you could "
                "not check your past conversations right now. Do not guess.")


def parse_marker(text: str) -> Optional[str]:
    """The search words when text is a direct-chat search request, else None."""
    stripped = (text or "").strip()
    if not stripped.upper().startswith(DIRECT_CHAT_MARKER):
        return None
    first_line = stripped[len(DIRECT_CHAT_MARKER):].splitlines()[0] if stripped[len(DIRECT_CHAT_MARKER):] else ""
    return first_line.strip().strip("\"'<>") or ""
