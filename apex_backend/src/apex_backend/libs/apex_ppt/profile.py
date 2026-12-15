"""
Audience / tone / depth / purpose profiler (Stage 3).

Produces a Profile object from the user message + context + history that
every downstream stage consults. This is what tilts the deck between a
2-page board brief and a 28-slide strategy review without the user having
to say so explicitly.

The profiler:
  - Runs a small LLM call (intent / profile prompts are cheap) for the
    nuanced cases.
  - Falls back to deterministic heuristics if the LLM call fails.
  - Honors an explicit slide count in the user message (e.g. "10 slides").
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import llm_json, prompts


AUDIENCES = ("c_suite", "investors", "internal_team", "clients", "technical", "general_public")
TONES = ("consulting", "pitch", "academic", "conversational")
DEPTHS = ("summary", "standard", "deep_dive")
PURPOSES = ("inform", "persuade", "instruct", "report")


# Depth ranges — both inclusive. Used as both guidance to the LLM and
# guardrails in code after the fact.
DEPTH_RANGES: Dict[str, range] = {
    "summary": range(5, 9),        # 5-8 slides
    "standard": range(10, 16),     # 10-15 slides
    "deep_dive": range(20, 31),    # 20-30 slides
}


@dataclass
class Profile:
    audience: str = "c_suite"
    tone: str = "consulting"
    depth: str = "standard"
    purpose: str = "persuade"
    slide_count: int = 12
    reasoning: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "audience": self.audience,
            "tone": self.tone,
            "depth": self.depth,
            "purpose": self.purpose,
            "slide_count": self.slide_count,
            "reasoning": self.reasoning,
        }


# ── Heuristic fallback ─────────────────────────────────────────────────────


# Accepts "20 slides", "20-slide", "20–slide" and Unicode hyphens (U+2010–U+2015).
_EXPLICIT_COUNT_RE = re.compile(r"\b(\d+)\s*[-\u2010-\u2015]?\s*(?:slides?|pages?)\b", re.IGNORECASE)


def _explicit_slide_count(text: str) -> Optional[int]:
    m = _EXPLICIT_COUNT_RE.search(text or "")
    if not m:
        return None
    try:
        n = int(m.group(1))
    except ValueError:
        return None
    return max(3, min(40, n))


_AUDIENCE_HINTS: Dict[str, tuple] = {
    "c_suite":       ("ceo", "cfo", "board", "c-suite", "leadership", "executive", "cxo"),
    "investors":     ("investor", "vc", "series", "pitch deck", "fundraise", "fundraising"),
    "internal_team": ("team", "all-hands", "ourselves", "internal"),
    "clients":       ("client", "customer", "prospect", "proposal"),
    "technical":     ("engineer", "architecture", "technical", "developer", "api", "infra"),
    "general_public":("public", "press", "media", "consumer"),
}

_TONE_HINTS: Dict[str, tuple] = {
    "consulting":      ("consulting", "mckinsey", "bcg", "bain", "strategy", "diagnostic"),
    "pitch":           ("pitch", "fundraise", "investor", "vc"),
    "academic":        ("academic", "research", "paper", "thesis", "scholarly"),
    "conversational":  ("informal", "casual", "friendly"),
}

_PURPOSE_HINTS: Dict[str, tuple] = {
    "persuade":   ("recommend", "proposal", "convince", "persuade", "pitch"),
    "instruct":   ("tutorial", "how to", "guide", "instruct", "teach"),
    "inform":     ("update", "status", "inform", "report out", "overview"),
    "report":     ("quarterly report", "annual report", "board report"),
}


def _best_match(text: str, groups: Dict[str, tuple], default: str) -> str:
    low = (text or "").lower()
    best = default
    best_hits = 0
    for key, words in groups.items():
        hits = sum(1 for w in words if w in low)
        if hits > best_hits:
            best_hits = hits
            best = key
    return best


def _heuristic_profile(user_message: str) -> Profile:
    """Pure-regex profiler. Runs when the LLM call is unavailable or fails."""
    low = (user_message or "").lower()

    # Depth
    if any(k in low for k in ("summary", "short", "brief", "quick", "tldr")):
        depth = "summary"
    elif any(k in low for k in ("deep dive", "comprehensive", "detailed", "long", "exhaustive", "full")):
        depth = "deep_dive"
    else:
        depth = "standard"

    audience = _best_match(user_message, _AUDIENCE_HINTS, "c_suite")
    tone = _best_match(user_message, _TONE_HINTS, "consulting")
    purpose = _best_match(user_message, _PURPOSE_HINTS, "persuade")

    explicit = _explicit_slide_count(user_message)
    if explicit is not None:
        slide_count = explicit
        # Re-classify depth from the explicit count so everything downstream
        # stays consistent.
        if slide_count < 9:
            depth = "summary"
        elif slide_count > 16:
            depth = "deep_dive"
        else:
            depth = "standard"
    else:
        default_counts = {"summary": 7, "standard": 12, "deep_dive": 22}
        slide_count = default_counts[depth]

    return Profile(
        audience=audience,
        tone=tone,
        depth=depth,
        purpose=purpose,
        slide_count=slide_count,
        reasoning="heuristic",
    )


# ── LLM-backed profiler ────────────────────────────────────────────────────


def profile_request(
    user_message: str,
    *,
    context_excerpt: str = "",
    conversation_history: Optional[List[Dict[str, str]]] = None,
    respect_explicit_count: bool = True,
) -> Profile:
    """Produce a Profile for the user's request.

    If `respect_explicit_count` is True and the user wrote an explicit
    slide count, that count is enforced even if the LLM suggests
    otherwise. This matches user expectations: when you say "make it 10
    slides", you want 10 slides.
    """
    history_tail = _format_history_tail(conversation_history or [])
    try:
        result = llm_json.call_json(
            prompts.profile_system_prompt(),
            prompts.profile_user_prompt(user_message, context_excerpt, history_tail),
            temperature=0.15,
            max_tokens=512,
            fallback=None,
            call_site="ppt_profile",
        )
    except Exception:
        result = None

    profile: Profile
    if isinstance(result, dict):
        audience = str(result.get("audience") or "c_suite").strip().lower()
        tone = str(result.get("tone") or "consulting").strip().lower()
        depth = str(result.get("depth") or "standard").strip().lower()
        purpose = str(result.get("purpose") or "persuade").strip().lower()

        if audience not in AUDIENCES:
            audience = "c_suite"
        if tone not in TONES:
            tone = "consulting"
        if depth not in DEPTHS:
            depth = "standard"
        if purpose not in PURPOSES:
            purpose = "persuade"

        try:
            slide_count = int(result.get("slide_count") or 0)
        except (TypeError, ValueError):
            slide_count = 0
        if slide_count < 3 or slide_count > 40:
            default_counts = {"summary": 7, "standard": 12, "deep_dive": 22}
            slide_count = default_counts[depth]

        profile = Profile(
            audience=audience,
            tone=tone,
            depth=depth,
            purpose=purpose,
            slide_count=slide_count,
            reasoning=str(result.get("reasoning") or ""),
        )
    else:
        profile = _heuristic_profile(user_message)

    if respect_explicit_count:
        explicit = _explicit_slide_count(user_message)
        if explicit is not None:
            profile.slide_count = explicit
            # Keep depth consistent with explicit count.
            if explicit < 9:
                profile.depth = "summary"
            elif explicit > 16:
                profile.depth = "deep_dive"
            else:
                profile.depth = "standard"

    # Optional operator cap (APEX_PPT_MAX_SLIDES) for inferred deck sizes; an
    # explicit count typed by the user is never reduced.
    if not (respect_explicit_count and _explicit_slide_count(user_message) is not None):
        profile.slide_count = _cap_slide_count(profile.slide_count)
    return profile


def _cap_slide_count(n: int) -> int:
    raw = (os.environ.get("APEX_PPT_MAX_SLIDES") or "").strip()
    if raw:
        try:
            return max(3, min(int(raw), int(n)))
        except ValueError:
            pass
    return int(n)


def _format_history_tail(history: List[Dict[str, str]], *, max_turns: int = 4) -> str:
    tail = history[-max_turns:]
    lines = []
    for m in tail:
        role = str(m.get("role") or "user")
        content = str(m.get("content") or "").replace("\n", " ")[:300]
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)
