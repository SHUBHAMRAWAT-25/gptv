"""Agent limits and text helpers: iteration and long-input limits, chunking, follow-up parsing.

Moved out of core.py unchanged; core.py re-imports every name here.
"""

import logging
import importlib
import os
from typing import List, Any
from app.core.guardrail_blocks import GuardrailBlockedError, is_blocked

# Same logger as core.py, so log lines keep their source name.
logger = logging.getLogger("app.features.chat.agent.core")


MAX_ITERATIONS = 12


# Override via environment variables at startup:
#   APEX_LONG_INPUT_THRESHOLD  — chars above which map-reduce activates (default 20 000 ≈ 5k tok)
#   APEX_MAPREDUCE_CHUNK_SIZE  — chars per chunk sent to Groq (default 17 000 ≈ 4.25k tok)
#   APEX_MAPREDUCE_WORKERS     — parallel Groq extraction calls (default 5)
#   APEX_MAPREDUCE_MAX_EXTRACT — max chars kept from each chunk extract (default 1 500)
LONG_INPUT_THRESHOLD  = int(os.environ.get("APEX_LONG_INPUT_THRESHOLD",  "20000"))


MAPREDUCE_CHUNK_SIZE  = int(os.environ.get("APEX_MAPREDUCE_CHUNK_SIZE",  "17000"))


MAPREDUCE_CHUNK_OVERLAP = 800   # chars of overlap to avoid split-boundary misses


MAPREDUCE_WORKERS     = int(os.environ.get("APEX_MAPREDUCE_WORKERS",     "5"))


MAPREDUCE_MAX_EXTRACT = int(os.environ.get("APEX_MAPREDUCE_MAX_EXTRACT", "1500"))


def _parse_followup_lines(raw: str, min_len: int = 8) -> List[str]:
    """Split LLM output into follow-up question lines; ignore errors and short junk."""
    if not raw or not str(raw).strip() or str(raw).strip().startswith("[ERROR]") or is_blocked(str(raw).strip()):
        return []
    out: List[str] = []
    for line in str(raw).strip().split("\n"):
        s = line.strip()
        if not s:
            continue
        s = s.lstrip("0123456789.-)•*- \t")
        if len(s) >= min_len:
            out.append(s)
        if len(out) >= 6:
            break
    return out[:3]


def _fallback_followup_questions() -> List[str]:
    """Used when follow-up LLM call fails or returns nothing parseable."""
    return [
        "Can you go deeper on one aspect of this?",
        "What are the main recent changes or debates around this topic?",
        "What should I read or watch next to learn more?",
    ]


def _split_text_chunks(text: str) -> List[str]:
    """Split text into overlapping chunks of MAPREDUCE_CHUNK_SIZE chars.

    Overlap prevents losing context that straddles a chunk boundary
    (e.g. a sentence whose subject is in chunk N and predicate in N+1).
    """
    chunks: List[str] = []
    start = 0
    step  = max(1, MAPREDUCE_CHUNK_SIZE - MAPREDUCE_CHUNK_OVERLAP)
    while start < len(text):
        end = min(start + MAPREDUCE_CHUNK_SIZE, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start += step
    return chunks


# Max length of the combined map-reduce result passed to the main model.
_MAPREDUCE_COMBINED_MAX = int(os.environ.get("APEX_MAPREDUCE_COMBINED_MAX", "28000"))


def _effective_user_message_for_llm(user_query: str, callbacks: Any) -> str:
    """Return the user text to send to the LLM, map-reducing very long pastes.

    Uses ``importlib.import_module(__name__)`` to resolve the compressor at call
    time so the chat path does not depend on brittle free-variable lookup (which
    can surface as ``NameError`` if a stale ``run_agent`` reference or partial
    reload leaves globals inconsistent).
    """
    if not user_query or len(user_query) <= LONG_INPUT_THRESHOLD:
        return user_query
    try:
        mod = importlib.import_module(__name__)
        compress = getattr(mod, "_mapreduce_compress", None)
        if callable(compress):
            return compress(user_query, (user_query or "")[:400], callbacks=callbacks)
    except GuardrailBlockedError:
        raise       # a blocked chunk ends the turn; it must not fall through to "truncate and carry on"
    except Exception as exc:
        logger.warning("[APEX agent] map-reduce failed (%s); truncating input", exc)
    logger.error(
        "[APEX agent] long input (%s chars) — map-reduce unavailable, hard truncating to %s",
        len(user_query),
        LONG_INPUT_THRESHOLD,
    )
    return (user_query or "")[:LONG_INPUT_THRESHOLD]
