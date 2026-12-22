"""
Layout schemas + depth requirements.

Every layout in the Layout Library has:

  - A strict JSON schema the content generator must produce.
  - Minimum content requirements (word counts, bullet counts, row counts)
    so QA can reject shallow slides deterministically.
  - A human description used inside the planner/content prompts so the
    LLM knows which layout to pick and what to populate.

The schemas here are intentionally lightweight (dict-driven) rather than
JSON-schema objects — this keeps validation fast and LLM prompts small.
Each layout entry has:
    {
        "description": str,            # used in prompts
        "required_fields": [str, ...], # must be present AND non-empty
        "min_counts": {field: int},    # list-like fields must have >= N items
        "min_word_count": int,         # sum of all textual content
        "category": str,               # narrative | content | data | diagnostic | hybrid
    }
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple


# Density and typography guidelines
MAX_BULLETS_PER_SLIDE = 6
MIN_BULLETS_PER_SLIDE = 2
MAX_WORDS_PER_BULLET = 20
MIN_BODY_FONT_PT = 16
MAX_TITLE_FONT_PT = 32
MIN_TITLE_FONT_PT = 24

# ── Core Standard Layouts (Whitelisted) ──────────────────────────────────
CORE_LAYOUTS: Tuple[str, ...] = (
    "title_slide",
    "executive_summary",
    "two_column",
    "three_column_cards",
    "comparison",
    "process_flow",
    "timeline",
    "four_box_matrix",
    "kpi_dashboard",
    "chart_slide",
    "data_table",
    "quote_callout",
    "recommendation_card",
    "image_headline",
    "section_divider",
    "closing_slide",
)

# Deterministic layout normalization aliases
LAYOUT_ALIASES: Dict[str, str] = {
    "title_body": "two_column",
    "title_bullets": "two_column",
    "pyramid": "process_flow",
    "stat_cards": "kpi_dashboard",
    "bar_chart_slide": "chart_slide",
    "line_chart_slide": "chart_slide",
    "pie_donut_slide": "chart_slide",
    "waterfall_chart": "chart_slide",
    "swot_matrix": "comparison",
    "ansoff_matrix": "four_box_matrix",
    "heat_map": "data_table",
    "scorecard": "kpi_dashboard",
    "fishbone_diagram": "process_flow",
    "mekko_chart": "chart_slide",
    "image_left_text_right": "image_headline",
    "appendix_data": "data_table",
    "thank_you": "closing_slide",
    "closing": "closing_slide",
}

DEFAULT_FALLBACK_LAYOUT = "two_column"


def trim_words(text: Any, max_words: int) -> str:
    """Shorten text to about ``max_words`` without cutting a sentence mid-way.

    Keeps whole sentences that fit; a single sentence a little over the cap is
    kept whole; otherwise cuts at the last clause break. Never appends "..."
    (a dangling fragment reads as broken content on a slide).
    """
    import re as _re
    t = " ".join(str(text or "").split())
    words = t.split()
    if max_words <= 0 or len(words) <= max_words:
        return t
    sentences = [x for x in _re.split(r"(?<=[.!?])\s+", t) if x]
    kept: List[str] = []
    count = 0
    for sentence in sentences:
        k = len(sentence.split())
        if count + k > max_words:
            break
        kept.append(sentence)
        count += k
    if kept:
        return " ".join(kept)
    first = sentences[0] if sentences else t
    if len(first.split()) <= int(max_words * 1.6) + 1:
        return first
    cut = " ".join(words[:max_words])
    breaks = [cut.rfind(c) for c in (",", ";", ":", " \u2014", " - ")]
    pos = max(breaks)
    if pos >= len(cut) * 0.5:
        cut = cut[:pos]
    cut = cut.rstrip(",;:-\u2014 ")
    if max_words > 10 and cut and cut[-1] not in ".!?":
        cut += "."
    return cut


def normalize_layout(layout_name: str) -> str:
    """Map any layout name to one of the 12 CORE_LAYOUTS with safe fallback."""
    raw = (layout_name or "").strip().lower()
    if raw in CORE_LAYOUTS:
        return raw
    if raw in LAYOUT_ALIASES:
        return LAYOUT_ALIASES[raw]
    return DEFAULT_FALLBACK_LAYOUT


# ── Structured Deck Contracts ───────────────────────────────────────────────

@dataclass
class SlideItem:
    label: str = ""
    text: str = ""
    value: str = ""
    subtext: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GraphicBrief:
    visual_kind: str = "none"  # "process" | "timeline" | "cards" | "chart" | "comparison" | "icon" | "risk_matrix"
    kind: str = "none"         # legacy compatibility alias
    purpose: str = ""
    topic: str = ""
    entities: List[str] = field(default_factory=list)
    facts_visualized: List[str] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)
    allowed_assets: List[str] = field(default_factory=list)
    prohibited_assets: List[str] = field(default_factory=list)
    source_fact_ids: List[str] = field(default_factory=list)
    chart_type: str = ""
    data: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.visual_kind == "none" and self.kind != "none":
            self.visual_kind = self.kind
        elif self.kind == "none" and self.visual_kind != "none":
            self.kind = self.visual_kind

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DeckBrief:
    """Pre-generation brief defining objective, grounding facts, and boundaries."""
    original_user_request: str
    normalized_topic: str
    presentation_objective: str
    audience: str = "c_suite"
    requested_subtopics: List[str] = field(default_factory=list)
    required_concepts: List[str] = field(default_factory=list)
    optional_concepts: List[str] = field(default_factory=list)
    excluded_concepts: List[str] = field(default_factory=list)
    source_documents: List[str] = field(default_factory=list)
    source_facts: List[str] = field(default_factory=list)
    source_citations: List[str] = field(default_factory=list)
    requested_tone: str = "consulting"
    requested_slide_count: Optional[int] = None
    maximum_slide_count: int = 10
    selected_theme: str = "nse_corporate"
    allowed_visual_types: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CandidateSlidePlan:
    """Dynamic candidate slide produced by the intent-driven planner."""
    slide_id: str
    purpose: str
    required_or_optional: str = "required"  # "required" | "optional"
    reason_for_inclusion: str = ""
    source_fact_ids: List[str] = field(default_factory=list)
    recommended_layout: str = "two_column"
    estimated_content_density: str = "medium"  # "low" | "medium" | "high"
    visual_intent: str = ""
    dependencies: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ── Layout Contract Limits ──────────────────────────────────────────────────
LAYOUT_CONTRACT_LIMITS: Dict[str, Dict[str, Any]] = {
    "title_slide": {
        "max_title_lines": 2,
        "max_subtitle_lines": 2,
        "allow_body": False,
    },
    "executive_summary": {
        "max_title_lines": 2,
        "min_points": 3,
        "max_points": 5,
        "max_words_per_point": 45,
    },
    "two_column": {
        "max_items_per_column": 5,
        "max_words_per_item": 40,
        "max_columns": 2,
    },
    "three_column_cards": {
        "exact_cards": 3,
        "max_heading_words": 8,
        "max_body_words": 80,
    },
    "process_flow": {
        "min_steps": 3,
        "max_steps": 5,
        "max_heading_words": 7,
        "max_description_words": 45,
    },
    "comparison": {
        "min_columns": 2,
        "max_columns": 3,
        "max_rows": 5,
        "max_words_per_cell": 30,
    },
    "timeline": {
        "min_milestones": 3,
        "max_milestones": 5,
        "max_heading_words": 6,
        "max_description_words": 40,
    },
    "four_box_matrix": {
        "exact_quadrants": 4,
        "max_points_per_quadrant": 4,
        "max_words_per_point": 25,
    },
    "recommendation_card": {
        "max_title_lines": 2,
        "max_next_steps": 4,
        "max_words_per_step": 30,
    },
    "kpi_dashboard": {
        "max_metrics": 4,
        "require_numeric": True,
    },
    "chart_slide": {
        "require_numeric": True,
        "require_source": True,
    },
    "data_table": {
        "max_rows": 6,
        "max_columns": 5,
    },
    "quote_callout": {
        "max_words": 65,
        "require_attribution": True,
    },
    "image_headline": {
        "max_points": 3,
        "require_topic_entities": True,
    },
    "closing_slide": {
        "max_title_lines": 2,
        "max_subtitle_lines": 2,
        "allow_dense_body": False,
    },
}


@dataclass
class SlideContract:
    id: str
    type: str  # must be in CORE_LAYOUTS
    title: str
    kicker: str = ""
    message: str = ""
    items: List[SlideItem] = field(default_factory=list)
    graphic: GraphicBrief = field(default_factory=GraphicBrief)
    source_ids: List[str] = field(default_factory=list)
    speaker_notes: str = ""
    category: str = "content"
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        out = {
            "id": self.id,
            "type": self.type,
            "layout": self.type,
            "action_title": self.title,
            "title": self.title,
            "kicker": self.kicker,
            "message": self.message,
            "items": [it.to_dict() for it in self.items],
            "graphic": self.graphic.to_dict(),
            "source_ids": list(self.source_ids),
            "speaker_notes": self.speaker_notes,
            "category": self.category,
        }
        for k, v in self.meta.items():
            if k not in out:
                out[k] = v
        return out


def coerce_to_slide_contract(slide: Dict[str, Any], index: int = 1) -> SlideContract:
    """Coerce any raw slide dict (legacy or new) into a strict SlideContract."""
    slide_id = str(slide.get("id") or f"slide-{index:02d}")
    raw_layout = str(slide.get("layout") or slide.get("type") or "two_column")
    layout = normalize_layout(raw_layout)
    title = str(slide.get("action_title") or slide.get("title") or "Slide Title")
    raw_kicker = str(slide.get("kicker") or "")
    if raw_kicker.lower() in ("evidence", "situation", "complication", "resolution", "cover", "closing", "divider", "appendix", "none", "pending"):
        kicker = ""
    else:
        kicker = raw_kicker
    message = str(slide.get("message") or slide.get("insight") or slide.get("body_text") or "")

    # Extract items
    items: List[SlideItem] = []
    if "items" in slide and isinstance(slide["items"], list):
        for it in slide["items"]:
            if isinstance(it, dict):
                items.append(SlideItem(
                    label=str(it.get("label") or ""),
                    text=str(it.get("text") or ""),
                    value=str(it.get("value") or ""),
                    subtext=str(it.get("subtext") or ""),
                ))
            elif isinstance(it, str):
                items.append(SlideItem(text=it))
    elif "bullets" in slide and isinstance(slide["bullets"], list):
        for b in slide["bullets"][:MAX_BULLETS_PER_SLIDE]:
            items.append(SlideItem(text=str(b)))
    elif "cards" in slide and isinstance(slide["cards"], list):
        for c in slide["cards"][:MAX_BULLETS_PER_SLIDE]:
            if isinstance(c, dict):
                items.append(SlideItem(
                    label=str(c.get("headline") or c.get("label") or ""),
                    text=str(c.get("body") or c.get("description") or c.get("context") or ""),
                    value=str(c.get("number") or c.get("value") or ""),
                ))
    elif "columns" in slide and isinstance(slide["columns"], list):
        for col in slide["columns"]:
            if isinstance(col, dict):
                col_header = str(col.get("header") or "")
                col_text = " • ".join(str(it) for it in col.get("items") or [])
                items.append(SlideItem(label=col_header, text=col_text))

    # Extract graphic
    raw_graphic = slide.get("graphic")
    if isinstance(raw_graphic, dict):
        graphic = GraphicBrief(
            kind=str(raw_graphic.get("kind") or "none"),
            topic=str(raw_graphic.get("topic") or ""),
            entities=list(raw_graphic.get("entities") or []),
            chart_type=str(raw_graphic.get("chart_type") or ""),
            data=dict(raw_graphic.get("data") or {}),
            labels=list(raw_graphic.get("labels") or []),
        )
    elif "chart" in slide and isinstance(slide["chart"], dict):
        graphic = GraphicBrief(
            kind="chart",
            chart_type=str(slide["chart"].get("type") or "bar"),
            data=dict(slide["chart"]),
        )
    else:
        graphic = GraphicBrief(kind="none")

    source_ids = [str(sid) for sid in slide.get("source_ids", []) or slide.get("source_refs", [])]
    speaker_notes = str(slide.get("speaker_notes") or "")

    meta = {
        k: v for k, v in slide.items()
        if k not in ("id", "type", "layout", "action_title", "title", "kicker", "message", "items", "graphic", "source_ids", "speaker_notes")
    }

    return SlideContract(
        id=slide_id,
        type=layout,
        title=title,
        kicker=kicker,
        message=message,
        items=items,
        graphic=graphic,
        source_ids=source_ids,
        speaker_notes=speaker_notes,
        category=LAYOUT_SPECS.get(layout, {}).get("category", "content"),
        meta=meta,
    )


# The canonical list of layouts. Order matters — it's the order shown
# to the LLM planner, and roughly reflects narrative usefulness.
LAYOUTS: Tuple[str, ...] = (
    # Narrative
    "title_slide",
    "section_divider",
    "executive_summary",
    # Content
    "title_body",
    "title_bullets",
    "two_column",
    "three_column_cards",
    "four_box_matrix",
    "timeline",
    "process_flow",
    "pyramid",
    # Data
    "stat_cards",
    "bar_chart_slide",
    "line_chart_slide",
    "pie_donut_slide",
    "data_table",
    "waterfall_chart",
    # Consulting / diagnostic
    "swot_matrix",
    "ansoff_matrix",
    "heat_map",
    "scorecard",
    "fishbone_diagram",
    "mekko_chart",
    # Hybrid
    "image_left_text_right",
    "quote_callout",
    "recommendation_card",
    "appendix_data",
)


# ── Layout specifications ───────────────────────────────────────────────────
# Depth requirements are tuned for "senior consultant written" feel. These
# are intentionally high — shallow slides are the #1 complaint with LLM
# PPT generators and we actively reject them in QA.

LAYOUT_SPECS: Dict[str, Dict[str, Any]] = {

    # ── Narrative ─────────────────────────────────────────────────────
    "title_slide": {
        "description": (
            "Cover slide: presentation title, subtitle, date, logo placeholder. "
            "Used only as slide 1."
        ),
        "required_fields": ["action_title", "subtitle"],
        "min_counts": {},
        "min_word_count": 6,
        "category": "narrative",
    },
    "section_divider": {
        "description": (
            "Chapter break. Large section title centered on accent-colored "
            "background; one-line subtitle optional."
        ),
        "required_fields": ["action_title"],
        "min_counts": {},
        "min_word_count": 4,
        "category": "narrative",
    },
    "executive_summary": {
        "description": (
            "3-5 takeaway boxes, each with a bold headline and 3-4 line "
            "description. Dense, high-impact, read first."
        ),
        "required_fields": ["action_title", "cards", "speaker_notes"],
        "min_counts": {"cards": 3},
        "min_word_count": 140,
        "category": "narrative",
    },

    # ── Content ───────────────────────────────────────────────────────
    "title_body": {
        "description": (
            "Title + one substantial paragraph (6-10 lines, 120+ words) of "
            "analysis. Use for deep context or rationale slides."
        ),
        "required_fields": ["action_title", "body_text", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 120,
        "category": "content",
    },
    "title_bullets": {
        "description": (
            "Title + 4-6 full-sentence bullets, each 15-25 words. Each bullet "
            "must independently support the title. No orphan bullets."
        ),
        "required_fields": ["action_title", "bullets", "speaker_notes"],
        "min_counts": {"bullets": 4},
        "min_word_count": 100,
        "category": "content",
    },
    "two_column": {
        "description": (
            "Side-by-side comparison. Each column has a header and 4-6 rows "
            "(bullet-sized). Great for before/after, option A vs B, us vs "
            "competitor."
        ),
        "required_fields": ["action_title", "columns", "speaker_notes"],
        "min_counts": {"columns": 2},
        "min_word_count": 120,
        "category": "content",
    },
    "three_column_cards": {
        "description": (
            "Three insight cards. Each card has icon placeholder, bold "
            "headline, and 4-5 line body."
        ),
        "required_fields": ["action_title", "cards", "speaker_notes"],
        "min_counts": {"cards": 3},
        "min_word_count": 120,
        "category": "content",
    },
    "four_box_matrix": {
        "description": (
            "Generic 2x2 matrix with quadrant labels and 3-4 lines of content "
            "per quadrant. Use when content is non-SWOT but still 4-way."
        ),
        "required_fields": ["action_title", "quadrants", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 160,
        "category": "content",
    },
    "timeline": {
        "description": (
            "4-7 milestones arranged left-to-right. Each milestone has a date, "
            "title, and 2-3 line description."
        ),
        "required_fields": ["action_title", "timeline", "speaker_notes"],
        "min_counts": {"timeline": 4},
        "min_word_count": 120,
        "category": "content",
    },
    "process_flow": {
        "description": (
            "4-6 numbered steps with titles and explanatory text per step. "
            "Use for methodologies, onboarding flows, diagnostic sequences."
        ),
        "required_fields": ["action_title", "steps", "speaker_notes"],
        "min_counts": {"steps": 4},
        "min_word_count": 120,
        "category": "content",
    },
    "pyramid": {
        "description": (
            "3-4 tier hierarchy, top = most important / smallest segment. "
            "Each tier has a label and a short description."
        ),
        "required_fields": ["action_title", "pyramid", "speaker_notes"],
        "min_counts": {"pyramid": 3},
        "min_word_count": 90,
        "category": "content",
    },

    # ── Data ──────────────────────────────────────────────────────────
    "stat_cards": {
        "description": (
            "3-5 KPI cards. Each card has a large number, label, trend "
            "indicator (up/down/flat), and 2-line context."
        ),
        "required_fields": ["action_title", "cards", "insight", "speaker_notes"],
        "min_counts": {"cards": 3},
        # On-slide body is title + KPI tiles + insight (speaker_notes excluded from wc)
        "min_word_count": 55,
        "category": "data",
    },
    "bar_chart_slide": {
        "description": (
            "Bar chart from structured data + insight annotation text + "
            "3-line analysis paragraph below."
        ),
        "required_fields": ["action_title", "chart", "insight", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 80,
        "category": "data",
    },
    "line_chart_slide": {
        "description": (
            "Line chart for trends. Annotate the inflection point. Include "
            "a 3-line analysis paragraph."
        ),
        "required_fields": ["action_title", "chart", "insight", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 80,
        "category": "data",
    },
    "pie_donut_slide": {
        "description": (
            "Donut chart showing share / composition. Include segment "
            "percentages and an insight summary."
        ),
        "required_fields": ["action_title", "chart", "insight", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 70,
        "category": "data",
    },
    "data_table": {
        "description": (
            "Full data table with bold header row, alternating row shading, "
            "optional highlight column, and footnote."
        ),
        "required_fields": ["action_title", "table", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 40,
        "category": "data",
    },
    "waterfall_chart": {
        "description": (
            "Bridge / waterfall chart for financial breakdowns with running "
            "totals and explicit starting/ending totals."
        ),
        "required_fields": ["action_title", "chart", "insight", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 80,
        "category": "data",
    },

    # ── Consulting / diagnostic ──────────────────────────────────────
    "swot_matrix": {
        "description": (
            "Classic 4-quadrant SWOT. Each quadrant has 4-5 substantive "
            "points (not keywords — full phrases)."
        ),
        "required_fields": ["action_title", "swot", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 180,
        "category": "diagnostic",
    },
    "ansoff_matrix": {
        "description": (
            "2x2 Ansoff growth matrix (Market Penetration / Product Dev / "
            "Market Dev / Diversification). Each quadrant has a strategy "
            "label and 3-4 lines of content."
        ),
        "required_fields": ["action_title", "quadrants", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 160,
        "category": "diagnostic",
    },
    "heat_map": {
        "description": (
            "Color-intensity grid. Row and column labels plus numeric or "
            "RAG scores in each cell."
        ),
        "required_fields": ["action_title", "table", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 60,
        "category": "diagnostic",
    },
    "scorecard": {
        "description": (
            "RAG status table with criteria, owner, status (R/A/G), and "
            "commentary columns."
        ),
        "required_fields": ["action_title", "table", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 60,
        "category": "diagnostic",
    },
    "fishbone_diagram": {
        "description": (
            "Cause-and-effect diagram. Central effect plus 4-6 branches, "
            "each branch with 2-3 sub-causes."
        ),
        "required_fields": ["action_title", "fishbone", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 120,
        "category": "diagnostic",
    },
    "mekko_chart": {
        "description": (
            "Proportional area (mekko) chart for market share. Each segment "
            "has width percentage and parts within it with their labels."
        ),
        "required_fields": ["action_title", "mekko", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 70,
        "category": "diagnostic",
    },

    # ── Hybrid ────────────────────────────────────────────────────────
    "image_left_text_right": {
        "description": (
            "Visual placeholder on the left, 5-7 insight bullets on the "
            "right. Image is a placeholder (solid color with caption) unless "
            "a real image is provided."
        ),
        "required_fields": ["action_title", "bullets", "speaker_notes"],
        "min_counts": {"bullets": 5},
        "min_word_count": 110,
        "category": "hybrid",
    },
    "quote_callout": {
        "description": (
            "Large pull quote, attribution, and 3-4 line supporting context "
            "paragraph beneath it."
        ),
        "required_fields": ["action_title", "quote", "body_text", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 80,
        "category": "hybrid",
    },
    "recommendation_card": {
        "description": (
            "Bold recommendation box plus rationale paragraph and 3 concrete "
            "next steps. Used as the resolution slide of an SCR arc."
        ),
        "required_fields": ["action_title", "recommendation", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 130,
        "category": "hybrid",
    },
    "appendix_data": {
        "description": (
            "Dense backup-slide data table with footnote sources. No "
            "insight annotation required (appendix-only)."
        ),
        "required_fields": ["action_title", "table"],
        "min_counts": {},
        "min_word_count": 30,
        "category": "hybrid",
    },

    # ── Core Standard Contract Layouts ────────────────────────────────
    "comparison": {
        "description": "Side-by-side comparison of two alternatives, options, or before/after states.",
        "required_fields": ["action_title", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 60,
        "category": "content",
    },
    "kpi_dashboard": {
        "description": "2-4 prominent metrics/KPI cards with values, labels, and analytical context.",
        "required_fields": ["action_title", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 40,
        "category": "data",
    },
    "chart_slide": {
        "description": "Analytical chart (bar, line, or donut) + takeaway insight annotation.",
        "required_fields": ["action_title", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 50,
        "category": "data",
    },
    "image_headline": {
        "description": "Structured real-world or schematic entity visual with headline & supporting analysis.",
        "required_fields": ["action_title", "speaker_notes"],
        "min_counts": {},
        "min_word_count": 50,
        "category": "hybrid",
    },
    "closing_slide": {
        "description": "Professional closing slide with Thank You, concise topic takeaway, and optional contact info.",
        "required_fields": ["action_title"],
        "min_counts": {},
        "min_word_count": 5,
        "category": "narrative",
    },
}


# ── Validation helpers ─────────────────────────────────────────────────────


def word_count_of_slide(slide: Dict[str, Any]) -> int:
    """Sum of visible textual content across all known slide fields.

    Speaker notes are excluded — they are supporting material, not on-slide
    content, and shouldn't be counted toward depth requirements.
    """
    total = 0

    def _wc(x: Any) -> int:
        s = str(x or "").strip()
        return len(s.split())

    for k in ("action_title", "title", "subtitle", "body_text", "insight", "message", "kicker"):
        total += _wc(slide.get(k, ""))

    for it in slide.get("items") or []:
        if isinstance(it, dict):
            total += _wc(it.get("label", "")) + _wc(it.get("text", "")) + _wc(it.get("value", "")) + _wc(it.get("subtext", ""))
        elif isinstance(it, str):
            total += _wc(it)

    for b in slide.get("bullets") or []:
        total += _wc(b)

    for card in slide.get("cards") or []:
        if isinstance(card, dict):
            # Executive / column cards
            total += (
                _wc(card.get("headline", ""))
                + _wc(card.get("body", ""))
                + _wc(card.get("label", ""))
                + _wc(card.get("impact", ""))
                + _wc(card.get("metric", ""))
            )
            for b in card.get("bullets") or []:
                total += _wc(b)
            # stat_cards KPI tiles
            total += (
                _wc(card.get("number", ""))
                + _wc(card.get("value", ""))
                + _wc(card.get("context", ""))
                + _wc(card.get("description", ""))
                + _wc(card.get("trend", ""))
            )

    for d in slide.get("strategic_drivers") or []:
        total += _wc(d)

    total += _wc(slide.get("executive_implication", ""))

    for col in slide.get("columns") or []:
        if isinstance(col, dict):
            total += _wc(col.get("header", ""))
            for it in col.get("items") or []:
                total += _wc(it)

    q = slide.get("quadrants") or {}
    if isinstance(q, dict):
        for qv in q.values():
            if isinstance(qv, dict):
                total += _wc(qv.get("label", ""))
                for it in qv.get("points") or []:
                    total += _wc(it)

    for m in slide.get("timeline") or []:
        if isinstance(m, dict):
            total += _wc(m.get("title", "")) + _wc(m.get("description", ""))

    for st in slide.get("steps") or []:
        if isinstance(st, dict):
            total += _wc(st.get("title", "")) + _wc(st.get("description", ""))

    for t in slide.get("pyramid") or []:
        if isinstance(t, dict):
            total += _wc(t.get("label", "")) + _wc(t.get("description", ""))

    tbl = slide.get("table") or {}
    if isinstance(tbl, dict):
        for h in tbl.get("headers") or []:
            total += _wc(h)
        for row in tbl.get("rows") or []:
            for c in row or []:
                total += _wc(c)
        total += _wc(tbl.get("footnote", ""))

    chart = slide.get("chart") or {}
    if isinstance(chart, dict):
        total += _wc(chart.get("annotation", "")) + _wc(chart.get("analysis", ""))

    swot = slide.get("swot") or {}
    if isinstance(swot, dict):
        for key in ("strengths", "weaknesses", "opportunities", "threats"):
            for it in swot.get(key) or []:
                total += _wc(it)

    fb = slide.get("fishbone") or {}
    if isinstance(fb, dict):
        total += _wc(fb.get("effect", ""))
        for bone in fb.get("bones") or []:
            if isinstance(bone, dict):
                total += _wc(bone.get("name", ""))
                for c in bone.get("causes") or []:
                    total += _wc(c)

    mek = slide.get("mekko") or {}
    if isinstance(mek, dict):
        for seg in mek.get("segments") or []:
            if isinstance(seg, dict):
                total += _wc(seg.get("label", ""))
                for p in seg.get("parts") or []:
                    if isinstance(p, dict):
                        total += _wc(p.get("label", ""))

    q = slide.get("quote") or {}
    if isinstance(q, dict):
        total += _wc(q.get("text", "")) + _wc(q.get("attribution", ""))

    r = slide.get("recommendation") or {}
    if isinstance(r, dict):
        total += _wc(r.get("headline", "")) + _wc(r.get("rationale", ""))
        for ns in r.get("next_steps") or []:
            total += _wc(ns)

    return total


def validate_slide(slide: Dict[str, Any]) -> List[str]:
    """Return a list of human-readable problems with a slide.

    Empty list means the slide passes schema + depth checks. Callers use
    this both in the content pass (retry on failure) and in QA (flag for
    enrichment).
    """
    problems: List[str] = []
    layout = slide.get("layout") or slide.get("type")
    if layout not in LAYOUT_SPECS:
        norm = normalize_layout(layout)
        if norm in LAYOUT_SPECS:
            layout = norm
        else:
            problems.append(f"unknown_layout:{layout}")
            return problems

    if not slide.get("action_title") and slide.get("title"):
        slide["action_title"] = slide["title"]

    spec = LAYOUT_SPECS[layout]

    for field_name in spec["required_fields"]:
        val = slide.get(field_name)
        # Treat empty strings / empty lists / empty dicts as missing.
        if val is None or (hasattr(val, "__len__") and len(val) == 0):
            problems.append(f"missing:{field_name}")

    for field_name, min_count in spec.get("min_counts", {}).items():
        val = slide.get(field_name) or []
        try:
            n = len(val)
        except TypeError:
            n = 0
        if n < min_count:
            problems.append(f"too_few:{field_name}({n}<{min_count})")

    wc = word_count_of_slide(slide)
    if wc < spec["min_word_count"]:
        problems.append(f"depth_low:{wc}<{spec['min_word_count']}")

    # MECE guard for bullet-like lists: list sizes must be between 3 and 7.
    # Outside that range usually signals a bad list structure.
    for key in ("bullets", "cards", "steps", "timeline", "pyramid"):
        lst = slide.get(key)
        if isinstance(lst, list) and lst:
            n = len(lst)
            if n < 3 or n > 7:
                problems.append(f"mece_range:{key}={n}")

    # Action title must be a full declarative sentence (>= 6 words, ends
    # in a word/period/dash — heuristic only, not perfect).
    title = str(slide.get("action_title") or "").strip()
    if layout not in ("title_slide", "section_divider", "appendix_data"):
        if len(title.split()) < 6:
            problems.append("action_title_too_short")

    # Every data/diagnostic layout must have an insight annotation.
    if spec["category"] in ("data",) and not str(slide.get("insight") or "").strip():
        problems.append("missing_insight_annotation")

    return problems


def is_valid(slide: Dict[str, Any]) -> bool:
    return not validate_slide(slide)
