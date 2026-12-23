"""
Surgical slide operations (slide_operation + slot_edit intents).

These operations mutate `active_deck` and commit a new version. They are
the path the `slide_operation` and `slot_edit` intents flow through:

  - add_slide(after_idx, topic, layout?)
  - remove_slides(indexes)
  - swap_slides(i, j)
  - reorder_slide(from_idx, to_idx)
  - replace_slide(idx, layout, topic)
  - change_layout(idx, new_layout)
  - add_speaker_notes_to_all()
  - change_theme(name)
  - add_footer(text)
  - enrich_slide(idx)

Each function returns the new DeckState. Callers are expected to
`session.commit(new_deck, action=...)` to record the version history
entry. We keep that out of these helpers so unit tests can run without
a SessionState.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from . import content as content_mod
from . import llm_json, prompts
from .context import AssembledContext
from .planner import NarrativePlan
from .schemas import LAYOUT_SPECS, validate_slide
from .state import DeckState, clone_deck
from .themes import DEFAULT_THEME, find_theme, theme_label

logger = logging.getLogger(__name__)


# ── NL -> structured op ───────────────────────────────────────────────────


def _topic_tail(user_message: str) -> str:
    """Text after with/about/to/for — the substance of a replace/add request."""
    s = (user_message or "").strip()
    for pat in (
        r"\bwith\s+(.+)$",
        r"\babout\s+(.+)$",
        r"\bto\s+(.+)$",
        r"\bfor\s+(.+)$",
    ):
        m = re.search(pat, s, re.IGNORECASE | re.DOTALL)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return ""


def _try_regex_slide_op(user_message: str, n_slides: int) -> Optional[Dict[str, Any]]:
    """Deterministic parse for common follow-ups (no LLM). Slides are 1-based."""
    if n_slides < 1 or not (user_message or "").strip():
        return None
    s = user_message.strip()
    low = s.lower()

    def _in_range(idx: int) -> bool:
        return 1 <= idx <= n_slides

    # The whole message is a theme change (also what the theme picker sends).
    m = re.fullmatch(
        r"(?:please\s+)?(?:change|switch|set|update)\s+(?:the\s+)?(?:deck\s+)?theme\s+to\s+(.+?)[.!]?",
        low,
    )
    if m and find_theme(m.group(1)):
        return {"op": "change_theme", "new_theme": find_theme(m.group(1))}

    # replace | change | update: "4th slide" or "slide 4"
    m = re.search(
        r"\b(?:replace|change|update|convert)\s+(?:the\s+)?"
        r"(?:(\d+)(?:st|nd|rd|th)\s+slide|slide\s*#?\s*(\d+))\b",
        low,
    )
    if m:
        idx = int(m.group(1) or m.group(2) or 0)
        if _in_range(idx):
            top = _topic_tail(s) or "Updated content per your request (keeps the deck narrative)."
            return {
                "op": "replace",
                "target_indexes": [idx],
                "new_layout": "",
                "topic": top,
            }
        return None

    m = re.search(
        r"\b(?:replace|change|update|convert)\s+slide\s*#?\s*(\d+)\b",
        low,
    )
    if m:
        idx = int(m.group(1))
        if _in_range(idx):
            return {
                "op": "replace",
                "target_indexes": [idx],
                "new_layout": "",
                "topic": _topic_tail(s) or "Updated content per your request (keeps the deck narrative).",
            }

    # remove | delete
    m = re.search(
        r"\b(?:remove|delete)\s+(?:the\s+)?"
        r"(?:(\d+)(?:st|nd|rd|th)\s+slide|slide\s*#?\s*(\d+))\b",
        low,
    )
    if m:
        idx = int(m.group(1) or m.group(2) or 0)
        if _in_range(idx):
            return {"op": "remove", "target_indexes": [idx]}

    m = re.search(r"\b(?:remove|delete)\s+slide\s*#?\s*(\d+)\b", low)
    if m:
        idx = int(m.group(1))
        if _in_range(idx):
            return {"op": "remove", "target_indexes": [idx]}

    # add after N
    m = re.search(
        r"\b(?:add|insert|append)\s+(?:a\s+)?slide\s+after\s+(?:slide\s*)?#?\s*(\d+)\b",
        low,
    )
    if m:
        after = int(m.group(1))
        if 0 <= after <= n_slides:
            return {
                "op": "add",
                "target_indexes": [after],
                "topic": _topic_tail(s) or "New supporting slide",
                "n_slides": 1,
                "new_layout": "title_bullets",
            }

    # swap
    m = re.search(
        r"\bswap\s+slides?\s*#?\s*(\d+)\s+(?:and|&|with)\s*#?\s*(\d+)\b",
        low,
    )
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if _in_range(a) and _in_range(b):
            return {"op": "swap", "target_indexes": [a, b]}

    return None


def mark_slide_title_edited(slide: Dict[str, Any]) -> None:
    """Prefix action_title with '* ' so the deck visibly shows a structural edit."""
    t = str(slide.get("action_title") or "").strip()
    if not t:
        return
    if not t.startswith("*"):
        slide["action_title"] = f"* {t}"
    slide["structural_edit"] = True


def parse_operation(user_message: str, deck: DeckState) -> Dict[str, Any]:
    """Parse NL into a structured op: regex first (reliable, no LLM), then LLM.

    Follow-up messages like "replace the 4th slide with a SWOT" must work even
    when the user intent was classified as refinement, not `slide_operation`.
    """
    titles = [str(s.get("action_title") or s.get("title") or f"Slide {i+1}") for i, s in enumerate(deck.slides)]
    rx = _try_regex_slide_op(user_message, len(deck.slides))
    if rx and str(rx.get("op") or "").lower() not in ("noop", ""):
        logger.info("[operations] regex slide op: %s", rx)
        return rx
    raw = llm_json.call_json(
        prompts.slide_op_system_prompt(active_slide_count=len(deck.slides)),
        prompts.slide_op_user_prompt(user_message=user_message, active_titles=titles),
        temperature=0.1,
        max_tokens=600,
        fallback=None,
        call_site="ppt_slide_op",
    )
    if not isinstance(raw, dict):
        return {"op": "noop", "raw_message": user_message}
    return raw


# ── Individual ops ────────────────────────────────────────────────────────


def add_slides(
    deck: DeckState,
    after_idx: int,
    topic: str,
    context: AssembledContext,
    *,
    layout: str = "title_bullets",
    n_slides: int = 1,
) -> DeckState:
    """Add n new slides after 1-based position `after_idx`.

    The new slides are generated through the same content generator used
    during initial build, so they match the deck's depth standards.
    """
    n_slides = max(1, min(5, int(n_slides or 1)))
    if layout not in LAYOUT_SPECS:
        layout = "title_bullets"

    # Build a tiny NarrativePlan containing only the new slides and
    # reuse generate_all_slides so we get retries + schema validation.
    plan_slides = []
    for i in range(n_slides):
        plan_slides.append({
            "index": after_idx + 1 + i,
            "layout": layout,
            "action_title": _one_liner_title(topic) or "New slide supporting the deck's central thesis",
            "role_in_arc": "evidence",
            "content_brief": topic or "",
            "source_anchors": (context.insights.quantitative_facts + context.insights.key_claims)[:4],
            "depth_target": "standard",
            "speaker_notes_hint": "Integrate this with the surrounding slides.",
        })

    plan = NarrativePlan(
        title=deck.title,
        subtitle=deck.subtitle,
        narrative_arc=deck.narrative_arc,
        situation=deck.situation,
        complication=deck.complication,
        resolution=deck.resolution,
        theme_suggestion=deck.theme,
        slides=plan_slides,
    )
    new_slides, _ = content_mod.generate_all_slides(plan, context)

    new_deck = clone_deck(deck)
    # Normalize after_idx to a valid insertion position.
    after_idx = max(0, min(after_idx, len(new_deck.slides)))
    new_deck.slides[after_idx:after_idx] = new_slides
    for s in new_slides:
        mark_slide_title_edited(s)
    _reindex(new_deck)
    return new_deck


def remove_slides(deck: DeckState, indexes: List[int]) -> DeckState:
    """Remove 1-based slide indexes. Non-existent indexes are ignored."""
    keep_indexes = set(indexes or [])
    new_deck = clone_deck(deck)
    new_deck.slides = [
        s for i, s in enumerate(new_deck.slides, start=1)
        if i not in keep_indexes
    ]
    _reindex(new_deck)
    return new_deck


def swap_slides(deck: DeckState, i: int, j: int) -> DeckState:
    """1-based swap."""
    new_deck = clone_deck(deck)
    n = len(new_deck.slides)
    if not (1 <= i <= n and 1 <= j <= n and i != j):
        return new_deck
    new_deck.slides[i - 1], new_deck.slides[j - 1] = new_deck.slides[j - 1], new_deck.slides[i - 1]
    _reindex(new_deck)
    return new_deck


def reorder_slide(deck: DeckState, from_idx: int, to_idx: int) -> DeckState:
    """Move a slide from `from_idx` to `to_idx` (both 1-based)."""
    new_deck = clone_deck(deck)
    n = len(new_deck.slides)
    if not (1 <= from_idx <= n):
        return new_deck
    to_idx = max(1, min(n, to_idx))
    slide = new_deck.slides.pop(from_idx - 1)
    new_deck.slides.insert(to_idx - 1, slide)
    _reindex(new_deck)
    return new_deck


def replace_slide(
    deck: DeckState,
    idx: int,
    context: AssembledContext,
    *,
    layout: str,
    topic: str,
) -> DeckState:
    """Replace slide at 1-based idx with a freshly generated slide."""
    new_deck = clone_deck(deck)
    n = len(new_deck.slides)
    if not (1 <= idx <= n):
        return new_deck
    if layout not in LAYOUT_SPECS:
        layout = new_deck.slides[idx - 1].get("layout", "title_bullets")

    plan = NarrativePlan(
        title=deck.title, subtitle=deck.subtitle,
        narrative_arc=deck.narrative_arc, situation=deck.situation,
        complication=deck.complication, resolution=deck.resolution,
        theme_suggestion=deck.theme,
        slides=[{
            "index": idx, "layout": layout,
            "action_title": _one_liner_title(topic) or "Updated slide addressing the requested topic",
            "role_in_arc": new_deck.slides[idx - 1].get("role_in_arc", "evidence"),
            "content_brief": topic,
            "source_anchors": (context.insights.quantitative_facts + context.insights.key_claims)[:4],
            "depth_target": "standard",
            "speaker_notes_hint": "",
        }],
    )
    original = new_deck.slides[idx - 1]
    if deck.generation_request:
        plan.slides[0]["generation_request"] = dict(deck.generation_request)
    if original.get("data_notice"):
        plan.slides[0]["data_notice"] = original["data_notice"]
        plan.slides[0]["source_anchors"] = list(original.get("source_anchors") or [])
        if layout == original.get("layout") and original.get("chart"):
            plan.slides[0]["chart_data"] = original["chart"]
    new_slides, _ = content_mod.generate_all_slides(plan, context)
    if new_slides:
        # Same layout keeps its visual variant; a new layout gets a fresh one.
        if layout == original.get("layout") and original.get("layout_variant"):
            new_slides[0]["layout_variant"] = original["layout_variant"]
        else:
            new_slides[0].pop("layout_variant", None)
        mark_slide_title_edited(new_slides[0])
        new_deck.slides[idx - 1] = new_slides[0]
    _reindex(new_deck)
    return new_deck


def change_layout(
    deck: DeckState,
    idx: int,
    new_layout: str,
    context: AssembledContext,
) -> DeckState:
    """Re-render a slide into a different layout, regenerating content."""
    if new_layout not in LAYOUT_SPECS:
        return deck
    return replace_slide(
        deck, idx, context,
        layout=new_layout,
        topic=deck.slides[idx - 1].get("action_title", ""),
    )


def add_speaker_notes_to_all(deck: DeckState) -> DeckState:
    """Generate baseline speaker notes for any slide missing them."""
    new_deck = clone_deck(deck)
    for s in new_deck.slides:
        if not str(s.get("speaker_notes") or "").strip():
            s["speaker_notes"] = _synthesize_notes(s)
    return new_deck


def change_theme(deck: DeckState, new_theme: str) -> DeckState:
    new_deck = clone_deck(deck)
    new_deck.theme = find_theme(new_theme) or DEFAULT_THEME
    return new_deck


def add_footer(deck: DeckState, footer_text: str) -> DeckState:
    """Footer is applied at render time; we stash it on the deck as a
    pseudo-field so the renderer picks it up. Using a dict field avoids
    changing DeckState schema.
    """
    new_deck = clone_deck(deck)
    new_deck.subtitle = new_deck.subtitle  # no-op, keep signature.
    # Stash on last_action so pipeline can pick it up.
    # We add a dedicated attribute via dict to preserve the subtitle.
    setattr(new_deck, "footer_text", footer_text.strip()[:160])
    return new_deck


def enrich_slide(
    deck: DeckState,
    idx: int,
    context: AssembledContext,
) -> DeckState:
    """Re-generate a slide with the same layout to deepen its content."""
    if not (1 <= idx <= len(deck.slides)):
        return deck
    current = deck.slides[idx - 1]
    return replace_slide(
        deck, idx, context,
        layout=current.get("layout", "title_bullets"),
        topic=(
            f"Deepen and enrich this slide. Original title: "
            f"{current.get('action_title', '')}. "
            "Keep same layout; add more specificity, quantification, and analytical depth."
        ),
    )


# ── Dispatcher ────────────────────────────────────────────────────────────


def apply_operation(
    deck: DeckState,
    operation: Dict[str, Any],
    context: AssembledContext,
) -> Tuple[DeckState, str]:
    """Apply a parsed operation dict to the deck. Returns (new_deck, action_description)."""
    op = str(operation.get("op") or "").strip().lower()
    targets = list(operation.get("target_indexes") or [])

    if op == "add":
        after_idx = (targets[-1] if targets else len(deck.slides))
        topic = str(operation.get("topic") or "")
        new_layout = str(operation.get("new_layout") or "title_bullets")
        n = int(operation.get("n_slides") or 1)
        new_deck = add_slides(deck, after_idx, topic, context, layout=new_layout, n_slides=n)
        return new_deck, f"added {n} slide(s) after {after_idx}"

    if op == "remove":
        new_deck = remove_slides(deck, targets)
        return new_deck, f"removed slides {targets}"

    if op == "swap" and len(targets) >= 2:
        new_deck = swap_slides(deck, targets[0], targets[1])
        return new_deck, f"swapped slides {targets[0]} and {targets[1]}"

    if op == "reorder" and targets and operation.get("new_position") is not None:
        new_deck = reorder_slide(deck, targets[0], int(operation["new_position"]))
        return new_deck, f"moved slide {targets[0]} to {operation['new_position']}"

    if op == "replace" and targets:
        new_deck = replace_slide(
            deck, targets[0], context,
            layout=str(operation.get("new_layout") or "title_bullets"),
            topic=str(operation.get("topic") or ""),
        )
        return new_deck, f"replaced slide {targets[0]}"

    if op == "change_layout" and targets:
        new_deck = change_layout(deck, targets[0], str(operation.get("new_layout") or ""), context)
        return new_deck, f"changed layout of slide {targets[0]} to {operation.get('new_layout')}"

    if op == "add_notes":
        new_deck = add_speaker_notes_to_all(deck)
        return new_deck, "added speaker notes to all slides"

    if op == "change_theme":
        new_deck = change_theme(deck, str(operation.get("new_theme") or ""))
        return new_deck, f"changed theme to {theme_label(new_deck.theme)}"

    if op == "add_footer":
        new_deck = add_footer(deck, str(operation.get("footer_text") or ""))
        return new_deck, f"added footer '{operation.get('footer_text', '')}'"

    if op == "enrich" and targets:
        new_deck = enrich_slide(deck, targets[0], context)
        return new_deck, f"enriched slide {targets[0]}"

    # Unknown / noop — return deck unchanged.
    return deck, "no-op"


# ── Helpers ───────────────────────────────────────────────────────────────


def _reindex(deck: DeckState) -> None:
    """Re-numbers slide indexes in place after insertions/deletions/moves."""
    for i, s in enumerate(deck.slides, start=1):
        s["index"] = i


def _one_liner_title(topic: str) -> str:
    """Turn a raw topic string into a declarative title if it isn't already."""
    s = " ".join((topic or "").split()).strip()
    if not s:
        return ""
    if len(s.split()) >= 8 and s[-1:].isalpha():
        return s.rstrip(".") + "."
    if len(s) < 60:
        return f"{s} — a focused insight supporting the central thesis"
    return s[:160]


def _synthesize_notes(slide: Dict[str, Any]) -> str:
    """Build simple speaker notes from the slide's on-slide content.

    Used by `add_speaker_notes_to_all` when a slide is missing notes; we
    don't round-trip to the LLM for this cheap case.
    """
    title = str(slide.get("action_title") or "")
    bullets = slide.get("bullets") or []
    body = slide.get("body_text") or ""
    parts = []
    if title:
        parts.append(f"Frame: {title}")
    if bullets:
        parts.append("Walk through each point, pausing on the most quantitative ones.")
    if body:
        parts.append("Read through the paragraph, emphasize the turning point in the middle.")
    parts.append("Transition by connecting this slide's conclusion to the next slide's question.")
    return " ".join(parts)
