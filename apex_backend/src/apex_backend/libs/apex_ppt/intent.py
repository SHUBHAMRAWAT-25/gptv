"""
Intent classifier (Stage 1).

Classifies every user message into one of:
  generate_new | set_base | edit_active_deck | followup_refinement |
  slide_operation | slot_edit | undo

The classifier uses two layers:
  1. A fast, deterministic keyword sieve that catches the clearly-worded
     cases (upload + "use as base", "undo", explicit slide ops). This is
     free and quick, and covers ~70% of real traffic.
  2. A single LLM call with the `intent_system_prompt()` that handles the
     ambiguous cases (including cases where the sieve disagrees with
     itself).

Output: IntentResult — a dataclass the pipeline can pattern-match on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import llm_json, prompts
from .themes import all_theme_names, canonical_theme, get_theme


# ── Keyword sieve ──────────────────────────────────────────────────────────

_UNDO_PATTERNS = (
    r"\bundo\b",
    r"\brevert\b",
    r"\broll\s*back\b",
    r"\bgo\s*back\b",
    r"\bprevious\s*version\b",
    r"\blast\s*version\b",
    r"\bversion\s+(\d+)\b",
)

_SET_BASE_PATTERNS = (
    r"\buse\s+this\s+as\s+(?:the\s+)?base\b",
    r"\bconvert\s+this\b",
    r"\bbase\s+template\b",
    r"\bwork\s+on\s+this\b",
    r"\buse\s+this\s+deck\b",
    r"\buse\s+this\s+file\b",
    r"\bstart\s+from\s+this\b",
    r"\bapply\s+(?:template|design|format)\b",
    r"\bchange\s+(?:theme|design)\s+to\b",
)

_SLIDE_OP_PATTERNS = (
    r"\badd\s+(?:a\s+)?slide\b",
    r"\binsert\s+(?:a\s+)?slide\b",
    r"\bappend\s+(?:a\s+)?slide\b",
    r"\bremove\s+(?:the\s+)?(?:\w+\s+)?slide\b",
    r"\bdelete\s+(?:slide|the\s+\w+\s+slide)\b",
    r"\bswap\s+slides?\b",
    r"\breorder\b",
    r"\bmove\s+slide\b",
    r"\bchange\s+(?:slide\s+\d+\s+)?layout\b",
    r"\bconvert\s+slide\s+\d+\b",
    r"\breplace\s+(?:the\s+)?(?:table|chart|slide)\b",
    r"\breplace\s+(?:the\s+)?\d+(?:st|nd|rd|th)\s+slide\b",
    r"\breplace\s+slide\s+\d+\b",
    r"\b(?:change|update)\s+(?:the\s+)?\d+(?:st|nd|rd|th)\s+slide\b",
    r"\b(?:change|update)\s+slide\s+\d+\b",
    r"\benrich\s+slide\b",
    r"\badd\s+speaker\s+notes\b",
    r"\badd\s+(?:a\s+)?(?:confidentiality\s+)?footer\b",
)

_SLOT_EDIT_PATTERNS = (
    r"\bchange\s+(?:the\s+)?title\s+of\s+slide\s+\d+",
    r"\bchange\s+the\s+number\b",
    r"\bchange\s+cell\b",
    r"\bchange\s+the\s+color\b",
    r"\brename\s+slide\s+\d+",
)

_REFINEMENT_PATTERNS = (
    r"\bmake\s+it\s+(shorter|longer|more\s+formal|more\s+concise|more\s+detailed)\b",
    r"\bchange\s+(?:the\s+)?(?:tone|style|theme)\b",
    r"\btighten\b",
    r"\bsimplify\b",
    r"\bmore\s+data\b",
    r"\bmore\s+visuals\b",
    # Follow-up phrasing ("fix the table", "improve slide 5", suggested-question replies)
    r"\b(fix|correct|polish|improve|refine|update)\b.*\b(slide|deck|table|chart|cards?|kpi)\b",
    r"\b(slide|deck|table|chart)\b.*\b(fix|improve|update|fill\s+in)\b",
    r"\b(yes|sure|ok|please)\b.*\b(add|do|try|go\s+ahead)\b",
)


def _match_any(text: str, patterns: Tuple[str, ...]) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def _extract_slide_indexes(text: str) -> List[int]:
    """Pull 1-based slide numbers out of "slide 3", "slides 5 and 7"."""
    found: List[int] = []
    for m in re.finditer(r"slides?\s+(\d+)(?:\s*(?:and|&|,)\s*(\d+))?", text, re.IGNORECASE):
        for g in m.groups():
            if g:
                try:
                    found.append(int(g))
                except ValueError:
                    pass
    # Dedup, preserve order.
    seen = set()
    out: List[int] = []
    for i in found:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _extract_requested_theme(text: str) -> str:
    low = text.lower()
    for name in all_theme_names():
        if name in low or name.replace("_", " ") in low:
            return canonical_theme(name)
    if "theme" not in low:
        return ""
    # Picker labels whose id differs from the label.
    for label, canonical in (
        ("green", "bcg_green"),
        ("red", "bain_red"),
        ("gr[ea]y", "light_neutral"),
        ("dark", "dark_neutral"),
    ):
        if re.search(rf"\bnse {label}\b", low):
            return canonical
    # "mckinsey", "bcg", "bain", "startup" etc.
    for fragment, canonical in (
        ("mckinsey", "nse_blue"),
        ("bcg", "bcg_green"),
        ("bain", "bain_red"),
        ("corporate", "nse_corporate"),
        ("startup", "dark_neutral"),
        ("dark", "dark_neutral"),
    ):
        if fragment in low:
            return canonical
    return ""


def _extract_requested_version(text: str) -> Optional[int]:
    m = re.search(r"version\s+(\d+)", text, re.IGNORECASE)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def _has_pptx_upload(store) -> bool:
    raw = getattr(store, "raw_bytes", {}) or {}
    return any(str(k).lower().endswith(".pptx") for k in raw)


# ── Result type ────────────────────────────────────────────────────────────

VALID_INTENTS = frozenset({
    "generate_new",
    "set_base",
    "edit_active_deck",
    "followup_refinement",
    "slide_operation",
    "slot_edit",
    "undo",
})


@dataclass
class IntentResult:
    intent: str
    confidence: float = 0.8
    target_slide_indexes: List[int] = field(default_factory=list)
    requested_theme: str = ""
    requested_version: Optional[int] = None
    reasoning: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent,
            "confidence": self.confidence,
            "target_slide_indexes": list(self.target_slide_indexes),
            "requested_theme": self.requested_theme,
            "requested_version": self.requested_version,
            "reasoning": self.reasoning,
        }


# ── Main classifier ────────────────────────────────────────────────────────


def classify(
    user_message: str,
    store,
    *,
    has_active_deck: bool,
    active_slide_count: int,
    conversation_history: Optional[List[Dict[str, str]]] = None,
) -> IntentResult:
    """Deterministic-then-LLM intent classification.

    The deterministic pass handles unambiguous cases fast. The LLM pass
    handles everything else and can override ONLY when the deterministic
    pass saw no strong signal (confidence < 0.9).
    """
    text = user_message or ""
    low = text.lower()
    has_upload = _has_pptx_upload(store)
    slide_idxs = _extract_slide_indexes(text)
    theme = _extract_requested_theme(text)
    version = _extract_requested_version(text)

    # ── 1. Deterministic wins ───────────────────────────────────────

    # Explicit undo trumps everything else.
    if _match_any(low, _UNDO_PATTERNS):
        return IntentResult(
            intent="undo", confidence=0.98,
            requested_version=version,
            reasoning="matched undo/revert keyword",
        )

    # Upload + explicit "use as base" language.
    if has_upload and _match_any(low, _SET_BASE_PATTERNS):
        return IntentResult(
            intent="set_base", confidence=0.95,
            requested_theme=theme,
            reasoning="pptx upload + set-base phrasing",
        )

    # No active deck and no upload? Only generate_new is possible.
    if not has_active_deck and not has_upload:
        return IntentResult(
            intent="generate_new", confidence=0.9,
            requested_theme=theme,
            reasoning="no active deck, no upload; fresh generation",
        )

    # No active deck but a pptx was uploaded -> set_base implicitly.
    if not has_active_deck and has_upload:
        return IntentResult(
            intent="set_base", confidence=0.9,
            requested_theme=theme,
            reasoning="pptx uploaded with no prior deck",
        )

    # Obvious slide operations on an active deck.
    if has_active_deck and _match_any(low, _SLIDE_OP_PATTERNS):
        return IntentResult(
            intent="slide_operation", confidence=0.92,
            target_slide_indexes=slide_idxs,
            requested_theme=theme,
            reasoning="matched slide-operation verb",
        )

    # Slot edits (single-element surgical edits).
    if has_active_deck and _match_any(low, _SLOT_EDIT_PATTERNS):
        return IntentResult(
            intent="slot_edit", confidence=0.88,
            target_slide_indexes=slide_idxs,
            reasoning="matched slot-edit phrasing",
        )

    # Refinement (style/tone/depth).
    if has_active_deck and _match_any(low, _REFINEMENT_PATTERNS):
        return IntentResult(
            intent="followup_refinement", confidence=0.85,
            requested_theme=theme,
            reasoning="matched refinement phrasing",
        )

    # ── 2. LLM arbitration for ambiguous cases ──────────────────────
    history_tail = _format_history_tail(conversation_history or [], max_turns=4)
    try:
        result = llm_json.call_json(
            prompts.intent_system_prompt(),
            prompts.intent_user_prompt(
                user_message=text,
                has_active_deck=has_active_deck,
                has_pptx_upload=has_upload,
                active_slide_count=active_slide_count,
                history_tail=history_tail,
            ),
            temperature=0.1,
            max_tokens=512,
            fallback=None,
            call_site="ppt_intent",
        )
    except Exception:
        result = None

    if isinstance(result, dict):
        intent = str(result.get("intent") or "").strip()
        if intent in VALID_INTENTS:
            return IntentResult(
                intent=intent,
                confidence=float(result.get("confidence") or 0.7),
                target_slide_indexes=list(result.get("target_slide_indexes") or slide_idxs),
                requested_theme=str(result.get("requested_theme") or theme),
                requested_version=result.get("requested_version"),
                reasoning=str(result.get("reasoning") or "llm classification"),
            )

    # ── 3. Final fallback ───────────────────────────────────────────
    # If there's an active deck, treat ambiguous requests as a refinement
    # rather than silently regenerating the entire deck.
    if has_active_deck:
        return IntentResult(
            intent="followup_refinement", confidence=0.5,
            target_slide_indexes=slide_idxs,
            requested_theme=theme,
            reasoning="fallback: active deck present, treating as refinement",
        )
    return IntentResult(
        intent="generate_new", confidence=0.5,
        requested_theme=theme,
        reasoning="fallback: no strong signal",
    )


def _format_history_tail(history: List[Dict[str, str]], *, max_turns: int = 4) -> str:
    tail = history[-max_turns:]
    lines = []
    for m in tail:
        role = str(m.get("role") or "user")
        content = str(m.get("content") or "").replace("\n", " ")[:300]
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)
