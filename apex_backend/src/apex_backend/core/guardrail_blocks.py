"""Guardrail block handling shared by llm_client, the agent, the orchestrators
and the chat routes (handoff/APEX_CALLSITE_PATCH_PROPOSAL.md, Part D).

The gateway refuses a request with HTTP 403 and a completion-shaped body that
carries a top-level ``guardrail`` key; llm_client turns that into a string that
starts with ``[GUARDRAIL_BLOCKED]`` (the contract the rest of APEX already
keys on). What was missing was everything AFTER that: each caller treated the
marker as ordinary model text, so a blocked turn kept going — follow-ups,
verification, the next research phase, memory ingestion — and the blocked
message itself was saved into history and long-term memory.

This module is import-light on purpose (stdlib only): it is imported by
llm_client at module load, and by tests that must not import llm_client (which
prints and reads env on import).
"""

from __future__ import annotations

import re
from typing import Any, Optional

BLOCK_MARKER = "[GUARDRAIL_BLOCKED]"

# llm_client appends the gateway's block category (pii | secret | jailbreak |
# injection | toxicity | exfiltration | social_engineering | unavailable) so the
# chat route can say something more useful than a generic refusal. It rides at
# the END of the marker string, in a tag that cannot occur in model prose.
_CATEGORY_TAG_RE = re.compile(r"\s*\[guardrail-category:([a-z_]+)\]\s*$")

GOVERNANCE_TEXT = (
    "This request has been restricted by organizational AI governance policies.\n"
    "The requested prompt or action is currently not permitted in this environment.\n"
    "For approved business requirements, please contact your AI administrator or raise a support request."
)

_CATEGORY_HINT = {
    "pii": (
        "Your message appears to contain a personal or financial identifier (for example an "
        "Aadhaar, PAN, card or bank account number). Please remove it and try again."
    ),
    "secret": (
        "Your message appears to contain a credential or secret key. Please remove it and try again."
    ),
    "toxicity": "Your message contains language that is not permitted in this environment.",
}

# Shown instead of a message that was withheld from history / memory.
WITHHELD_HISTORY_TEXT = "[message withheld by policy]"


class GuardrailBlockedError(BaseException):
    """Raised inside a multi-step pipeline (map-reduce, research, PPT) when one
    of its LLM calls comes back blocked: the whole turn stops there instead of
    carrying on with the next call, which would be blocked too.

    A BaseException, deliberately (like asyncio.CancelledError): these pipelines
    are full of ``except Exception: fall back and carry on`` handlers, and a
    block is a verdict, not a failure to recover from. A plain Exception would
    be swallowed by the first of them. routes_chat._run_agent_thread is the one
    place that catches it, and turns it into the governance message."""

    def __init__(self, text: str = ""):
        super().__init__(text or BLOCK_MARKER)
        self.text = text or BLOCK_MARKER


def is_blocked(text: Any) -> bool:
    return isinstance(text, str) and text.startswith(BLOCK_MARKER)


def contains_block(text: Any) -> bool:
    """A blocked marker ANYWHERE in the text — research and deck pipelines can
    embed a blocked sub-call's marker in the middle of a report."""
    return isinstance(text, str) and BLOCK_MARKER in text


def blocked_answer(message: str = "", payload: Optional[dict] = None) -> str:
    """The string llm_client returns for a blocked call."""
    out = f"{BLOCK_MARKER} {message or ''}".rstrip()
    g = (payload or {}).get("guardrail") if isinstance(payload, dict) else None
    cat = g.get("category") if isinstance(g, dict) else None
    if isinstance(cat, str) and re.fullmatch(r"[a-z_]{2,32}", cat):
        out += f" [guardrail-category:{cat}]"
    return out


def blocked_category(text: Any) -> Optional[str]:
    if not isinstance(text, str):
        return None
    m = _CATEGORY_TAG_RE.search(text)
    return m.group(1) if m else None


def friendly_block_message(text: Any) -> str:
    """What the person should read for a blocked turn (never the raw marker)."""
    hint = _CATEGORY_HINT.get(blocked_category(text) or "")
    return f"{hint}\n\n{GOVERNANCE_TEXT}" if hint else GOVERNANCE_TEXT


def raise_if_blocked(text: Any) -> Any:
    """Return ``text`` unchanged, or raise GuardrailBlockedError if it is a
    blocked marker. For the first call of a multi-call pipeline."""
    if is_blocked(text):
        raise GuardrailBlockedError(text)
    return text


def blocked_result(text: str) -> dict:
    """A run_agent-shaped result for a blocked turn (see universal_agent
    ``run_agent`` docstring): no follow-ups, no verification, no artifacts."""
    return {
        "answer": text if is_blocked(text) else blocked_answer(str(text or "")),
        "tool_calls": [],
        "confidence": 0.0,
        "confidence_label": "Blocked",
        "unverified": [],
        "followup_questions": [],
        "excel_bytes": None,
        "excel_filename": None,
        "pdf_bytes": None,
        "thinking_steps": [],
        "reflections": [],
        "guardrail_blocked": True,
    }
