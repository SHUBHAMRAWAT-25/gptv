"""
Narrative planner (Stage 4, LLM Call 1).

Designs the whole deck in ONE pass:
  - Title, subtitle
  - SCR arc (situation / complication / resolution)
  - Per-slide layout selection and action titles
  - Source-anchor assignments per slide (which facts must be proven)

This output is the skeleton. Stage 5 (content.py) fills in the per-slide
body content in parallel. Keeping the planner separate lets us trade off
LLM calls: one big call is cheap and coherent, N small calls are rich
but easier to parallelize.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import llm_json, prompts
from .context import AssembledContext, InsightPool
from .profile import Profile, _explicit_slide_count
from .schemas import (
    CORE_LAYOUTS,
    LAYOUTS,
    LAYOUT_SPECS,
    CandidateSlidePlan,
    DeckBrief,
    normalize_layout,
)
from .state import DeckState
from .themes import DEFAULT_THEME, all_theme_names

logger = logging.getLogger(__name__)


@dataclass
class NarrativePlan:
    title: str
    subtitle: str
    narrative_arc: str
    situation: str
    complication: str
    resolution: str
    theme_suggestion: str
    slides: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "subtitle": self.subtitle,
            "narrative_arc": self.narrative_arc,
            "situation": self.situation,
            "complication": self.complication,
            "resolution": self.resolution,
            "theme_suggestion": self.theme_suggestion,
            "slides": list(self.slides),
        }


# ── Visual Layout Families for Non-Repetition ────────────────────────────────
LAYOUT_FAMILIES: Dict[str, str] = {
    "title_slide": "cover",
    "section_divider": "divider",
    "closing_slide": "closing",
    "executive_summary": "summary",
    "recommendation_card": "synthesis",
    "quote_callout": "quote",
    "process_flow": "process",
    "timeline": "timeline",
    "comparison": "comparison",
    "four_box_matrix": "matrix",
    "kpi_dashboard": "kpi",
    "stat_cards": "kpi",
    "chart_slide": "chart",
    "data_table": "table",
    "two_column": "columns_2",
    "three_column_cards": "columns_3",
}

# Topic-neutral strategic lenses used to expand or diversify any deck dynamically
_ANALYTICAL_LENSES = [
    ("CURRENT LANDSCAPE", "Baseline performance and structural drivers shape {focus} priorities", "kpi_dashboard", "Quantify baseline metrics, operational benchmarks, and primary value drivers for {focus}."),
    ("EXECUTION WORKFLOW", "End-to-end delivery sequence operationalizes {focus} across core teams", "process_flow", "Detail the step-by-step operating workflow, handoffs, and quality gates for {focus}."),
    ("CAPABILITY MATRIX", "Strategic evaluation maps {focus} across impact, readiness, and risk", "four_box_matrix", "Structure key trade-offs, priorities, dependencies, and guardrails for {focus}."),
    ("TRADE-OFF ANALYSIS", "Target {focus} model resolves baseline bottlenecks and scaling limits", "comparison", "Contrast current-state constraints against the target-state operating model for {focus}."),
    ("IMPLEMENTATION ROADMAP", "Phased rollout aligns {focus} milestones, ownership, and readiness", "timeline", "Map chronological execution phases, deliverables, and governance checkpoints for {focus}."),
    ("OPERATIONAL SCORECARD", "Workstream benchmarks establish accountability and SLA tracking for {focus}", "data_table", "Compare workstreams, target metrics, owners, timelines, and status for {focus}."),
    ("ARCHITECTURE & MODEL", "Foundational architecture and operating guardrails anchor {focus} execution", "two_column", "Break down technical/operational pillars alongside governance controls for {focus}."),
    ("QUANTITATIVE TREND", "Trajectory analysis highlights measurable impact and momentum across {focus}", "chart_slide", "Visualize quantitative trends, comparative benchmarks, and strategic implications for {focus}."),
    ("STRATEGIC PILLARS", "Three reinforcing pillars sustain durable advantage across {focus}", "three_column_cards", "Synthesize the three core strategic pillars, impact metrics, and enablers for {focus}."),
    ("EXECUTIVE PERSPECTIVE", "Leadership alignment reinforces disciplined execution and trust around {focus}", "quote_callout", "Highlight the overarching strategic thesis, core commitment, and governance imperative for {focus}."),
    ("PATH FORWARD", "Prioritized initiatives and clear ownership accelerate {focus} outcomes", "recommendation_card", "Summarize the core recommendation, rationale, and immediate 90-day next steps for {focus}."),
]


def _clean_deck_title(raw_query: str) -> str:
    """Turn a user prompt like 'Create a 30-slide deck on X covering Y' into a crisp cover title."""
    txt = " ".join((raw_query or "").split()).strip()
    if not txt:
        return "Executive Presentation"
    # Strip prompt instruction prefixes (e.g. 'Create a 30-slide comprehensive annual ... on/about/for')
    cleaned = re.sub(
        r"^(?:please\s+)?(?:create|make|build|generate|draft|prepare|write|design)\s+"
        r"(?:an?\s+)?(?:\d+\s*[-–—]?\s*(?:slides?|pages?|slide\s+deck)\s+)?",
        "",
        txt,
        flags=re.IGNORECASE,
    ).strip()
    cleaned = re.sub(
        r"^(?:comprehensive|annual|detailed|executive|board|brief|short|strategic|full)?\s*"
        r"(?:executive\s+)?(?:board\s+)?(?:presentation|deck|ppt|powerpoint|slides?|overview|briefing)\s*"
        r"(?:about|on|for|regarding|of|covering)?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    cleaned = re.sub(r"^(?:on|about|for|regarding)\s+", "", cleaned, flags=re.IGNORECASE).strip()
    # If the prompt still mentions 'roadmap/strategy/plan for X', format as clean 'X: Strategic Transformation Roadmap'
    m_for = re.match(
        r"^(?:(?:comprehensive|annual|detailed|executive|strategic|full)\s+)*"
        r"(?:[\w\s-]{0,45}?\b(?:roadmap|strategy|plan|report|deck)\s+(?:for|on|of)\s+)(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if m_for:
        subject = m_for.group(1).strip()
        subject_head = re.split(r"\s+(?:covering|including|focusing\s+on|with\s+focus\s+on)\s+", subject, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        if len(subject_head) >= 2:
            cleaned = f"{subject_head}: Strategic Transformation Roadmap" if "roadmap" in cleaned.lower() else subject_head
    # Always isolate the core topic before trailing 'covering / including / focusing on' clauses
    head = re.split(r"\s+(?:covering|including|focusing\s+on|with\s+focus\s+on)\s+", cleaned, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    if len(head) >= 2:
        cleaned = head
    if not cleaned:
        cleaned = txt
    # Capitalize first letter if lower
    cleaned = cleaned[0].upper() + cleaned[1:]
    if len(cleaned) > 95:
        cleaned = cleaned[:92].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return cleaned


def _extract_query_concepts(clean_q: str, insights: InsightPool) -> List[str]:
    """Extract distinct subtopics/concepts from the user's request and grounding insights."""
    concepts: List[str] = []
    # Check for explicit 'covering X, Y, and Z' / 'about X, Y' / 'including X, Y' lists
    m = re.search(r"\b(?:covering|including|focusing\s+on|with|topics?:)\s+(.+)$", clean_q, re.IGNORECASE)
    tail = m.group(1) if m else ""
    if not tail and ":" in clean_q:
        tail = clean_q.split(":", 1)[1]
    if tail:
        tail = re.split(r"[.\n]", tail)[0]
        parts = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", tail)
        for p in parts:
            p_clean = p.strip(" .;:-\"'")
            p_clean = re.sub(r"^(?:its|their|our|key|some)\s+", "", p_clean, flags=re.IGNORECASE).strip()
            if 3 <= len(p_clean) <= 60 and not re.match(r"^\d+\s*slides?$", p_clean, re.I):
                if p_clean.lower() == "dangers":
                    concepts.append("Potential dangers")
                else:
                    concepts.append(p_clean[0].upper() + p_clean[1:])

    q_lower = clean_q.lower()
    for kw, label in (
        ("benefits", "Benefits"),
        ("useful applications", "Useful applications"),
        ("applications", "Useful applications"),
        ("use cases", "Core Applications & Use Cases"),
        ("risks", "Risks"),
        ("dangers", "Potential dangers"),
        ("recommendation", "Strategic Recommendations"),
        ("compliance", "Regulatory Compliance & Governance"),
        ("regulatory", "Regulatory Compliance & Governance"),
    ):
        if re.search(r"\b" + re.escape(kw) + r"\b", q_lower) and not any(c.lower() == label.lower() for c in concepts):
            concepts.append(label)

    if insights and insights.topics:
        for t in insights.topics:
            t_clean = str(t or "").strip()
            if t_clean and t_clean not in concepts:
                concepts.append(t_clean)

    # Deduplicate preserving order
    seen = set()
    out: List[str] = []
    for c in concepts:
        k = c.lower()
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out[:12]


def _build_dynamic_subtopics(
    topic: str,
    required_concepts: List[str],
    insights: Optional[InsightPool] = None,
) -> List[tuple]:
    """Build topic-grounded, non-repeating slide templates for ANY subject domain."""
    clean_topic = (topic or "Core Strategy").strip()
    focus_items = list(required_concepts or [])
    if insights and getattr(insights, "topics", None):
        for t in insights.topics:
            if t and t not in focus_items:
                focus_items.append(t)
    if not focus_items:
        focus_items = [
            f"{clean_topic} Performance",
            f"{clean_topic} Architecture",
            f"{clean_topic} Operations",
            f"{clean_topic} Governance",
        ]

    anchors_pool = []
    if insights:
        anchors_pool = list((insights.quantitative_facts or []) + (insights.key_claims or []))

    generated: List[tuple] = []
    total_needed = max(len(_ANALYTICAL_LENSES), len(focus_items) * 2)
    for idx in range(total_needed):
        lens = _ANALYTICAL_LENSES[idx % len(_ANALYTICAL_LENSES)]
        focus = focus_items[idx % len(focus_items)]
        kicker = f"{focus[:28].upper()}" if idx < len(focus_items) else lens[0]
        action_title = lens[1].format(focus=focus)
        layout = lens[2]
        brief = lens[3].format(focus=focus)
        if anchors_pool:
            anchor_hint = anchors_pool[idx % len(anchors_pool)]
            brief = f"{brief} Ground analysis in: {anchor_hint[:140]}"
        generated.append((kicker, action_title, layout, brief))
    return generated


# ── Planner ───────────────────────────────────────────────────────────────


def extract_deck_brief(
    user_query: str,
    context: AssembledContext,
    profile: Profile,
    requested_theme: str = "",
) -> DeckBrief:
    """Analyze the user request and assembled context to produce a structured DeckBrief.

    Derives normalized_topic and required subtopics cleanly from the user prompt and
    source insights so decks work flexibly for any domain.
    """
    clean_q = (user_query or "").strip()
    q_lower = clean_q.lower()

    # Clean, versatile topic extraction (no substring bugs like 'ai' inside 'detail')
    normalized_topic = _clean_deck_title(clean_q)
    if re.fullmatch(r"ai|artificial\s+intelligence", normalized_topic, re.IGNORECASE):
        normalized_topic = "Artificial intelligence"
    if re.search(r"\b(mom|minutes of meeting)\b", q_lower):
        normalized_topic = "Minutes of Meeting"

    required = _extract_query_concepts(clean_q, context.insights)
    if not required:
        required = ["Current Landscape", "Core Analysis", "Strategic Impact"]

    optional = ["Context & Definition", "Governance & Risk Controls"]

    # Exclude unrequested boilerplate topics unless explicitly requested in the query
    boilerplate_candidates = [
        ("AI history", ("history", "timeline", "origin", "evolution")),
        ("Market size", ("market size", "tam", "valuation", "market share")),
        ("Implementation roadmap", ("roadmap", "rollout plan", "implementation plan")),
        ("Cryptocurrency", ("crypto", "blockchain")),
        ("Space exploration", ("space", "mars")),
    ]
    excluded = [
        label for label, kws in boilerplate_candidates
        if not any(re.search(r"\b" + re.escape(kw) + r"\b", q_lower) for kw in kws)
    ]

    source_docs = [str(k) for k in getattr(context, "source_names", []) or []]
    source_facts = (
        (context.insights.quantitative_facts if context.insights else [])[:10] +
        (context.insights.key_claims if context.insights else [])[:10]
    )

    theme = requested_theme or DEFAULT_THEME
    if theme not in all_theme_names():
        theme = DEFAULT_THEME

    has_source = bool(source_facts or source_docs)
    explicit_count = _explicit_slide_count(clean_q)
    max_slides = explicit_count if explicit_count else profile.slide_count

    return DeckBrief(
        original_user_request=clean_q,
        normalized_topic=normalized_topic,
        presentation_objective=f"Present an objective, well-structured analysis of {normalized_topic}",
        audience=profile.audience,
        requested_subtopics=required,
        required_concepts=required,
        optional_concepts=optional,
        excluded_concepts=excluded,
        source_documents=source_docs,
        source_facts=source_facts,
        source_citations=source_docs[:5],
        requested_tone=profile.tone,
        requested_slide_count=explicit_count,
        maximum_slide_count=max_slides,
        selected_theme=theme,
        allowed_visual_types=["comparison", "process", "cards", "table", "timeline"],
    )


# Preferred layout pools for the wizard's "Layout style" choice.
# Title slide is never remapped; "auto" leaves layout choice to the planner.
_LAYOUT_BIAS_POOLS = {
    "consulting": (
        "four_box_matrix", "three_column_cards", "swot_matrix",
        "recommendation_card", "scorecard", "ansoff_matrix", "heat_map",
        "executive_summary",
    ),
    "narrative": (
        "title_bullets", "title_body", "two_column", "timeline",
        "process_flow", "executive_summary", "quote_callout", "pyramid",
    ),
    "data": (
        "stat_cards", "bar_chart_slide", "line_chart_slide", "pie_donut_slide",
        "data_table", "waterfall_chart", "mekko_chart", "scorecard",
    ),
    "minimal": (
        "title_body", "title_bullets", "two_column", "executive_summary",
    ),
}
LAYOUT_BIAS_CHOICES = ("auto",) + tuple(_LAYOUT_BIAS_POOLS)


def _layout_bias_note(layout_bias: str) -> str:
    if layout_bias and layout_bias != "auto" and layout_bias in _LAYOUT_BIAS_POOLS:
        pool = ", ".join(_LAYOUT_BIAS_POOLS[layout_bias])
        return (
            f"\n\nLAYOUT STYLE BIAS ({layout_bias}): Prefer these layouts for "
            f"content slides (keep slide 1 as title_slide): {pool}."
        )
    return ""


def plan_deck(
    user_query: str,
    context: AssembledContext,
    profile: Profile,
    *,
    prior_deck: Optional[DeckState] = None,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    requested_theme: str = "",
    grounding: str = "open",
    deck_brief: Optional[DeckBrief] = None,
    layout_bias: str = "auto",
) -> NarrativePlan:
    """Build the deck plan.

    Dynamically plans only slides necessary to explain the request according to
    the DeckBrief. Rejects unrequested boilerplate (history, market size, roadmap).
    """
    brief = deck_brief or extract_deck_brief(user_query, context, profile, requested_theme)
    history_tail = _format_history_tail(conversation_history or [])
    prior_deck_json = json.dumps(
        _compact_prior_deck(prior_deck), ensure_ascii=False
    )[:3000] if prior_deck else ""

    slide_count = brief.maximum_slide_count
    if grounding == "strict" and context.total_chars > 0:
        max_content_slides = max(3, context.total_chars // 600)
        slide_count = min(slide_count, max_content_slides + 1)

    system = prompts.planner_system_prompt(
        target_slides=slide_count,
        audience=profile.audience,
        tone=profile.tone,
        depth=profile.depth,
        grounding=grounding,
        deck_brief=brief,
    )
    user = prompts.planner_user_prompt(
        user_query=user_query,
        context=context.full_text_preview[:6000],
        insights_json=context.insights.to_compact_json(max_chars=3500),
        prior_deck_json=prior_deck_json,
        history_tail=history_tail,
        deck_brief=brief,
    ) + _layout_bias_note(layout_bias)
    if getattr(context, "presentation_source", None):
        from .pdf_source import planner_evidence
        user += planner_evidence(context)

    api_url = (os.environ.get("LLM_API_URL") or "").lower()
    if slide_count >= 16 and "11434" in api_url:
        logger.info("[apex_ppt.planner] Large deck (%s slides) on local Ollama; using dynamic structured plan generator", slide_count)
        raw_fallback = _dynamic_fallback_plan(brief, context.insights)
        return _coerce_plan(raw_fallback.to_dict(), profile, requested_theme, context.insights, brief=brief)

    result = llm_json.call_json(
        system, user,
        temperature=0.35,
        max_tokens=6144 if slide_count >= 16 else 4096,
        fallback=None,
        call_site="ppt_planner",
    )

    if not isinstance(result, dict):
        logger.warning("[apex_ppt.planner] LLM plan failed; using dynamic brief fallback skeleton")
        raw_fallback = _dynamic_fallback_plan(brief, context.insights)
        return _coerce_plan(raw_fallback.to_dict(), profile, requested_theme, context.insights, brief=brief)

    plan = _coerce_plan(result, profile, requested_theme, context.insights, brief=brief)
    return plan


def _compact_prior_deck(deck: DeckState) -> Dict[str, Any]:
    """Shrink a DeckState to the minimum the planner needs to plan an edit.

    We don't want to blow the token budget with a 40-slide verbatim deck;
    only titles + layouts + narrative metadata are useful at this stage.
    """
    return {
        "title": deck.title,
        "narrative_arc": deck.narrative_arc,
        "situation": deck.situation,
        "complication": deck.complication,
        "resolution": deck.resolution,
        "theme": deck.theme,
        "slides": [
            {
                "index": s.get("index", i + 1),
                "layout": s.get("layout"),
                "action_title": s.get("action_title"),
                "role_in_arc": s.get("role_in_arc", ""),
            }
            for i, s in enumerate(deck.slides)
        ],
    }


def _coerce_plan(
    raw: Dict[str, Any],
    profile: Profile,
    requested_theme: str,
    insights: InsightPool,
    *,
    brief: Optional[DeckBrief] = None,
) -> NarrativePlan:
    """Coerce LLM output into a NarrativePlan, scrubbing invalid layouts.

    We don't reject a bad layout — we substitute a safe default and log,
    so the pipeline always makes forward progress.
    """
    theme_suggestion = (str(raw.get("theme_suggestion") or "").strip().lower())
    if requested_theme:
        theme_suggestion = requested_theme
    if theme_suggestion not in all_theme_names():
        theme_suggestion = DEFAULT_THEME

    raw_slides = raw.get("slides") or []
    slides: List[Dict[str, Any]] = []
    for i, s in enumerate(raw_slides):
        if not isinstance(s, dict):
            continue
        raw_l = str(s.get("layout") or "")
        if raw_l in LAYOUT_SPECS:
            layout = raw_l
        else:
            layout = normalize_layout(raw_l)

        anchors = s.get("source_anchors") or []
        if not isinstance(anchors, list):
            anchors = []
        anchors = [str(a)[:300] for a in anchors if str(a).strip()][:6]

        slides.append({
            "index": int(s.get("index") or (i + 1)),
            "layout": layout,
            "action_title": str(s.get("action_title") or f"Slide {i+1}").strip(),
            "kicker": str(s.get("kicker") or "").strip(),
            "visual_intent": str(s.get("visual_intent") or s.get("graphic") or "").strip(),
            "role_in_arc": str(s.get("role_in_arc") or "").strip().lower() or "evidence",
            "content_brief": str(s.get("content_brief") or "").strip(),
            "source_anchors": anchors,
            "depth_target": str(s.get("depth_target") or "standard").strip().lower(),
            "speaker_notes_hint": str(s.get("speaker_notes_hint") or "").strip(),
        })

    # Force slide 1 to be title_slide with a clean executive title (never raw command prompt).
    clean_cover_title = _clean_deck_title(
        str(raw.get("title") or (brief.normalized_topic if brief else "") or "Executive Presentation")
    )
    if slides:
        slides[0]["layout"] = "title_slide"
        slides[0]["role_in_arc"] = "cover"
        s0_title = str(slides[0].get("action_title") or "").strip()
        if (
            not s0_title
            or re.match(r"^(?:create|make|build|generate|draft|prepare)\s+", s0_title, re.I)
            or re.search(r"\b(?:comprehensive|annual)\s+(?:strategic\s+)?(?:transformation\s+)?roadmap\s+for\b", s0_title, re.I)
        ):
            slides[0]["action_title"] = clean_cover_title
        else:
            slides[0]["action_title"] = _clean_deck_title(s0_title)
    else:
        slides.append({
            "index": 1, "layout": "title_slide",
            "action_title": clean_cover_title,
            "role_in_arc": "cover", "content_brief": "", "source_anchors": [],
            "depth_target": "standard", "speaker_notes_hint": "",
        })

    # If deck has >= 4 slides and slide 2 is not executive_summary, guide slide 2
    if len(slides) >= 4 and slides[1].get("layout") not in ("executive_summary", "title_slide", "closing_slide"):
        if slides[1].get("layout") in ("two_column", "title_bullets", "title_body"):
            slides[1]["layout"] = "executive_summary"
            slides[1]["kicker"] = "EXECUTIVE SUMMARY"
            slides[1]["role_in_arc"] = "situation"

    # Filter out excluded boilerplate concepts
    if brief and brief.excluded_concepts:
        patterns = [re.compile(r'\b' + re.escape(e.lower()) + r'\b') for e in brief.excluded_concepts]
        filtered = []
        for s in slides:
            # Never exclude title_slide or closing_slide
            if s.get("layout") in ("title_slide", "closing_slide"):
                filtered.append(s)
                continue
            txt = f"{s.get('action_title', '')} {s.get('content_brief', '')} {s.get('kicker', '')}".lower()
            if not any(p.search(txt) for p in patterns):
                filtered.append(s)
        slides = filtered

    # Deduplicate slides by normalized action_title
    seen_titles = set()
    deduped = []
    for s in slides:
        norm_t = re.sub(r'[^a-z0-9]+', '', s.get("action_title", "").lower())
        if norm_t and norm_t in seen_titles:
            continue
        if norm_t:
            seen_titles.add(norm_t)
        deduped.append(s)
    slides = deduped

    # Guarantee closing slide as the final slide
    if not any(s.get("layout") == "closing_slide" for s in slides):
        slides.append({
            "index": len(slides) + 1,
            "layout": "closing_slide",
            "action_title": "Key Takeaways & Open Discussion",
            "kicker": "CLOSING",
            "visual_intent": "topic takeaway card and open discussion prompt",
            "role_in_arc": "closing",
            "content_brief": f"Recap core takeaway for {brief.normalized_topic if brief else 'the presentation'} and invite discussion.",
            "source_anchors": [],
            "depth_target": "standard",
            "speaker_notes_hint": "Recap main findings, thank the audience, and open for questions.",
        })
    else:
        # Move closing slide to the end if it's not last
        closing_idx = next(i for i, s in enumerate(slides) if s.get("layout") == "closing_slide")
        if closing_idx != len(slides) - 1:
            closing_slide = slides.pop(closing_idx)
            slides.append(closing_slide)

    # ── Strict Layout Variety & Non-Repetition Enforcement ───────────────────
    explicit_target = _explicit_slide_count(brief.original_user_request) if brief else None
    topic_label = (brief.normalized_topic if brief else "") or clean_cover_title
    dynamic_subtopics = _build_dynamic_subtopics(
        topic_label,
        list(brief.required_concepts) if brief else [],
        insights,
    )
    anchor_pool = list((insights.quantitative_facts or []) + (insights.key_claims or [])) if insights else []

    content_layout_pool = [
        "executive_summary",
        "kpi_dashboard",
        "process_flow",
        "four_box_matrix",
        "comparison",
        "timeline",
        "data_table",
        "two_column",
        "chart_slide",
        "three_column_cards",
        "quote_callout",
        "recommendation_card",
    ]

    def _pick_distinct_layout(desired: str, prev_lay: str, next_lay: Optional[str] = None) -> str:
        prev_fam = LAYOUT_FAMILIES.get(prev_lay, prev_lay)
        next_fam = LAYOUT_FAMILIES.get(next_lay, next_lay) if next_lay else None
        des_fam = LAYOUT_FAMILIES.get(desired, desired)
        if desired != prev_lay and des_fam != prev_fam and (
            not next_lay or (desired != next_lay and des_fam != next_fam)
        ):
            return desired
        for cand in content_layout_pool:
            cf = LAYOUT_FAMILIES.get(cand, cand)
            if cand != prev_lay and cf != prev_fam and (
                not next_lay or (cand != next_lay and cf != next_fam)
            ):
                return cand
        return desired

    # Trim if explicit_target is smaller than planned count (e.g. prompt asked for 4 or 7 slides)
    if explicit_target and len(slides) > explicit_target:
        cover = slides[0]
        closing = next((s for s in reversed(slides) if s.get("layout") == "closing_slide"), None)
        middle = [s for s in slides[1:] if s is not closing]
        keep_n = max(1, explicit_target - (2 if closing else 1))
        slides = [cover] + middle[:keep_n] + ([closing] if closing else [])

    # Expand dynamically if explicit_target > current slides (e.g. 7-slide or 30-slide deck)
    if explicit_target and explicit_target > len(slides):
        closing = slides[-1] if slides[-1].get("layout") == "closing_slide" else None
        if closing:
            slides = slides[:-1]

        req_concepts = list(brief.required_concepts) if brief else []
        sub_ptr = 0
        while len(slides) + (1 if closing else 0) < explicit_target:
            curr_pos = len(slides) + 1
            is_penultimate = (curr_pos == explicit_target - 1)

            # Insert topic-grounded section dividers every 6 slides for large decks (>= 15 slides)
            if explicit_target >= 15 and curr_pos in (7, 13, 19, 25, 31, 37) and not is_penultimate:
                sec_num = curr_pos // 6
                concept_focus = req_concepts[(sec_num - 1) % len(req_concepts)] if req_concepts else topic_label
                sec_titles = [
                    f"Landscape & Core Drivers: {concept_focus}",
                    f"Operational Execution & Architecture: {concept_focus}",
                    f"Performance, Scale & Risk Controls: {concept_focus}",
                    f"Roadmap, Governance & Value Realization: {concept_focus}",
                    f"Strategic Horizons & Accountability: {concept_focus}",
                ]
                sec_title = sec_titles[(sec_num - 1) % len(sec_titles)]
                slides.append({
                    "index": curr_pos,
                    "layout": "section_divider",
                    "action_title": sec_title,
                    "kicker": f"SECTION 0{sec_num}",
                    "visual_intent": "Section transition divider",
                    "role_in_arc": "divider",
                    "content_brief": f"Transition into {sec_title.lower()}.",
                    "source_anchors": anchor_pool[:2],
                    "depth_target": "standard",
                    "speaker_notes_hint": f"Introduce {sec_title}.",
                })
                continue

            sub = dynamic_subtopics[sub_ptr % len(dynamic_subtopics)]
            sub_ptr += 1

            prev_layout = slides[-1].get("layout") if slides else "title_slide"
            desired_lay = "recommendation_card" if is_penultimate else sub[2]
            chosen_layout = _pick_distinct_layout(desired_lay, prev_layout)

            slides.append({
                "index": curr_pos,
                "layout": chosen_layout,
                "action_title": sub[1],
                "kicker": sub[0],
                "visual_intent": f"Executive {chosen_layout} visualization",
                "role_in_arc": "resolution" if is_penultimate else "evidence",
                "content_brief": sub[3],
                "source_anchors": anchor_pool[sub_ptr % max(1, len(anchor_pool)):][:3] if anchor_pool else [],
                "depth_target": "standard",
                "speaker_notes_hint": f"Address {sub[0].lower()} and strategic milestones for {topic_label}.",
            })

        if closing:
            closing["index"] = len(slides) + 1
            slides.append(closing)

    # Guarantee zero consecutive identical layouts or layout families across ALL decks
    for i in range(1, len(slides) - 1):
        prev_layout = slides[i - 1].get("layout")
        curr_layout = slides[i].get("layout")
        if curr_layout in ("title_slide", "section_divider", "closing_slide"):
            continue
        next_layout = slides[i + 1].get("layout") if i + 1 < len(slides) - 1 else None
        slides[i]["layout"] = _pick_distinct_layout(curr_layout, prev_layout, next_layout)

    # Trim to maximum slide count if brief specified and not explicit target
    if brief and brief.maximum_slide_count and not explicit_target and len(slides) > brief.maximum_slide_count:
        closing = next((s for s in reversed(slides) if s.get("layout") == "closing_slide"), None)
        slides = slides[:brief.maximum_slide_count]
        if closing and slides[-1].get("layout") != "closing_slide":
            slides[-1] = closing

    # Re-index in order.
    for i, s in enumerate(slides):
        s["index"] = i + 1

    return NarrativePlan(
        title=clean_cover_title[:160],
        subtitle=str(raw.get("subtitle") or f"Strategic Analysis: {topic_label}").strip()[:200],
        narrative_arc=str(raw.get("narrative_arc") or "SCR").strip().upper() or "SCR",
        situation=str(raw.get("situation") or f"Current landscape and core drivers for {topic_label}.").strip(),
        complication=str(raw.get("complication") or f"Key operational challenges and execution priorities across {topic_label}.").strip(),
        resolution=str(raw.get("resolution") or f"Disciplined execution, measurable KPIs, and clear governance unlock sustainable impact for {topic_label}.").strip(),
        theme_suggestion=theme_suggestion,
        slides=slides,
    )


def _dynamic_fallback_plan(
    brief: DeckBrief,
    insights: InsightPool,
) -> NarrativePlan:
    """Deterministic, topic-grounded plan built strictly from the DeckBrief."""
    title = _clean_deck_title(brief.original_user_request) if brief.original_user_request else f"Analysis of {brief.normalized_topic}"
    plan_slides: List[Dict[str, Any]] = [
        {
            "index": 1,
            "layout": "title_slide",
            "action_title": title,
            "kicker": "EXECUTIVE BRIEFING",
            "role_in_arc": "cover",
            "content_brief": f"Strategic analysis and evaluation of {brief.normalized_topic}.",
            "source_anchors": (insights.quantitative_facts + insights.key_claims)[:3],
            "depth_target": "standard",
            "speaker_notes_hint": "Introduce the presentation objectives and overview.",
        },
        {
            "index": 2,
            "layout": "executive_summary",
            "action_title": f"Executive Summary: Core Landscape of {brief.normalized_topic}",
            "kicker": "EXECUTIVE SUMMARY",
            "role_in_arc": "situation",
            "content_brief": f"Executive overview of core strategic drivers, scope, and objectives for {brief.normalized_topic}.",
            "source_anchors": (insights.quantitative_facts + insights.key_claims)[:3],
            "depth_target": "standard",
            "speaker_notes_hint": "Set context and explain foundational drivers.",
        },
    ]

    layout_cycle = ["kpi_dashboard", "process_flow", "four_box_matrix", "comparison", "timeline", "data_table", "two_column", "three_column_cards", "chart_slide", "recommendation_card"]
    last_layout = "executive_summary"
    for i, req in enumerate(brief.required_concepts):
        req_lower = req.lower()
        if any(k in req_lower for k in ("risk", "threat", "trade-off", "versus", "comparison")):
            layout = "comparison"
        elif any(k in req_lower for k in ("roadmap", "timeline", "milestone", "phase", "quarter", "horizon")):
            layout = "timeline"
        elif any(k in req_lower for k in ("matrix", "priorit", "quadrant", "assessment", "evaluat")):
            layout = "four_box_matrix"
        elif any(k in req_lower for k in ("architecture", "foundation", "platform", "modernization", "cloud")):
            layout = "two_column"
        elif any(k in req_lower for k in ("benefit", "advantage", "opp", "pillar", "green", "energy")):
            layout = "three_column_cards"
        elif any(k in req_lower for k in ("process", "flow", "step", "pipeline", "lifecycle", "recovery")):
            layout = "process_flow"
        elif any(k in req_lower for k in ("metric", "kpi", "number", "performance", "indicator", "latency", "scale")):
            layout = "kpi_dashboard"
        else:
            layout = layout_cycle[i % len(layout_cycle)]

        last_family = LAYOUT_FAMILIES.get(last_layout, last_layout)
        curr_family = LAYOUT_FAMILIES.get(layout, layout)
        if layout == last_layout or curr_family == last_family:
            for alt in layout_cycle:
                alt_fam = LAYOUT_FAMILIES.get(alt, alt)
                if alt != last_layout and alt_fam != last_family:
                    layout = alt
                    break
        last_layout = layout

        plan_slides.append({
            "index": len(plan_slides) + 1,
            "layout": layout,
            "action_title": f"{req}: Strategic Drivers and Operational Execution",
            "kicker": req[:32].upper(),
            "role_in_arc": "evidence",
            "content_brief": f"Focused analysis of {req} within the scope of {brief.normalized_topic}.",
            "source_anchors": (insights.quantitative_facts + insights.key_claims)[:4],
            "depth_target": "standard",
            "speaker_notes_hint": f"Highlight critical dimensions and metrics for {req}.",
        })

    # Strategic synthesis / recommendations slide
    plan_slides.append({
        "index": len(plan_slides) + 1,
        "layout": "recommendation_card",
        "action_title": f"Strategic Path Forward & Governance for {brief.normalized_topic}",
        "kicker": "STRATEGIC RECOMMENDATIONS",
        "role_in_arc": "resolution",
        "content_brief": f"Actionable recommendations, governance principles, and next steps for {brief.normalized_topic}.",
        "source_anchors": (insights.quantitative_facts + insights.key_claims)[:3],
        "depth_target": "standard",
        "speaker_notes_hint": "Summarize strategic priorities, governance guardrails, and next steps.",
    })

    # Closing slide
    plan_slides.append({
        "index": len(plan_slides) + 1,
        "layout": "closing_slide",
        "action_title": "Key Takeaways & Open Discussion",
        "kicker": "CLOSING",
        "role_in_arc": "closing",
        "content_brief": f"Disciplined execution, measurable milestones, and governance oversight drive sustainable value for {brief.normalized_topic}.",
        "source_anchors": [],
        "depth_target": "standard",
        "speaker_notes_hint": "Invite discussion and address questions.",
    })

    for idx, s in enumerate(plan_slides):
        s["index"] = idx + 1

    return NarrativePlan(
        title=title,
        subtitle=f"Executive Briefing: {brief.normalized_topic}",
        narrative_arc="SCR",
        situation=f"Overview of {brief.normalized_topic} drivers and operating context.",
        complication=f"Execution priorities across {', '.join(brief.required_concepts[:3])}.",
        resolution=f"Disciplined execution, clear KPIs, and governance deliver measurable impact for {brief.normalized_topic}.",
        theme_suggestion=brief.selected_theme,
        slides=plan_slides,
    )


def _pad_or_trim_slides(
    slides: List[Dict[str, Any]],
    target: int,
    insights: InsightPool,
    *,
    topic: str = "Core Strategy",
    required_concepts: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Enforce exact slide count dynamically anchored to the topic."""
    if len(slides) == target:
        return slides

    if len(slides) > target:
        preserved_tail: List[Dict[str, Any]] = []
        keepers = {"recommendation_card", "appendix_data", "closing_slide"}
        for s in slides[target:]:
            if s.get("layout") in keepers:
                preserved_tail.append(s)
        trimmed = slides[:target]
        if preserved_tail:
            trimmed[-1] = preserved_tail[0]
        for i, s in enumerate(trimmed):
            s["index"] = i + 1
        return trimmed

    out = list(slides)
    sub_ptr = 0
    pad_pool = ["kpi_dashboard", "process_flow", "four_box_matrix", "comparison", "timeline", "data_table", "two_column", "recommendation_card"]
    dynamic_subs = _build_dynamic_subtopics(topic, list(required_concepts or []), insights)
    while len(out) < target:
        sub = dynamic_subs[sub_ptr % len(dynamic_subs)]
        sub_ptr += 1
        prev_layout = out[-1].get("layout") if out else "title_slide"
        prev_family = LAYOUT_FAMILIES.get(prev_layout, prev_layout)
        chosen_layout = sub[2]
        if chosen_layout == prev_layout or LAYOUT_FAMILIES.get(chosen_layout) == prev_family:
            for alt_l in pad_pool:
                if alt_l != prev_layout and LAYOUT_FAMILIES.get(alt_l) != prev_family:
                    chosen_layout = alt_l
                    break

        out.append({
            "index": len(out) + 1,
            "layout": chosen_layout,
            "action_title": sub[1],
            "kicker": sub[0],
            "visual_intent": f"Executive {chosen_layout} visualization",
            "role_in_arc": "evidence",
            "content_brief": sub[3],
            "source_anchors": (insights.quantitative_facts + insights.key_claims)[:4],
            "depth_target": "standard",
            "speaker_notes_hint": f"Address {sub[0].lower()} and strategic priorities.",
        })
    return out


def _fallback_plan(
    user_query: str,
    insights: InsightPool,
    profile: Profile,
    requested_theme: str,
) -> NarrativePlan:
    """Deterministic plan we use when the LLM planner fails."""
    from .context import AssembledContext
    dummy_ctx = AssembledContext(insights=insights)
    brief = extract_deck_brief(user_query, dummy_ctx, profile, requested_theme)
    return _dynamic_fallback_plan(brief, insights)


def _format_history_tail(history: List[Dict[str, str]], *, max_turns: int = 4) -> str:
    tail = history[-max_turns:]
    lines = []
    for m in tail:
        role = str(m.get("role") or "user")
        content = str(m.get("content") or "").replace("\n", " ")[:300]
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)
