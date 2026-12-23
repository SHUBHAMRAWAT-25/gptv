"""
All LLM system prompts used by the pipeline.

Keeping prompts centralized (a) makes them reviewable as a single artifact,
(b) lets us version and A/B test them without hunting across modules, and
(c) makes the McKinsey-standard rules enforceable in exactly one place.

Each prompt function returns a string so callers can inject dynamic pieces
(context sizes, slide counts, audience) without mutating a template.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .schemas import LAYOUTS, LAYOUT_SPECS

PPT_ASK_MARKER = "To build this deck I need your content."


# ── Shared McKinsey-standard guardrails ─────────────────────────────────────
# These rules are injected into every prompt that produces slide content.
# Edit in ONE place to affect planner + content + QA uniformly.

MCKINSEY_STANDARD = """\
THE MCKINSEY STANDARD (non-negotiable):
- ONE SLIDE = ONE INSIGHT. The title IS the conclusion. Supporting content
  exists only to prove that title.
- ACTION TITLES ONLY. Every action_title is a full declarative sentence
  of 8-18 words stating the conclusion. Never a label. Never a topic.
  Good: "Revenue declined 40% in Q3 because churn accelerated in SMB"
  Bad:  "Revenue Trends"
- SCR FLOW. The deck as a whole follows Situation -> Complication ->
  Resolution. Every slide fits into one of those acts.
- MECE. Every list (bullets, cards, columns, steps) is Mutually Exclusive
  and Collectively Exhaustive. No overlap. No gaps. 3-7 items only.
- NO ORPHAN BULLETS. Each bullet directly supports the slide title; if
  it doesn't, it does not belong on this slide.
- DATA HAS A "SO WHAT". Every chart and table carries an insight annotation
  that states the business implication, not just what the chart shows.
- RICH DEPTH. Bullets are full analytical sentences of 15-25 words each.
  Matrices have 3-4 lines per quadrant. No shallow 3-bullet filler.
- GROUND IN SOURCE. Use only facts present in the provided source context.
  If a number or name is not in the source, do not invent it — say so in
  speaker notes instead.
"""
GROUNDING_RULES_STRICT = """\
SOURCE-ONLY MODE. The ONLY allowed origin of facts is the provided SOURCE MATERIAL.
ALLOWED without a source: slide structure; titles that restate or organise source facts;
agenda and section dividers; transitions and framing sentences; the executive-summary
and next-steps scaffolding built from source facts; speaker notes that explain how to
present a slide using only source facts; the user's own instructions about tone,
audience, length and emphasis.
FORBIDDEN: any number, percentage, currency amount, date, name, quote, regulation,
benchmark, trend or claim that does not appear in SOURCE MATERIAL; outside knowledge;
"typical" or "industry average" figures; invented examples; placeholder statistics.
If the source does not support a slide you would normally include, DROP that slide
and use fewer slides. Never pad. Every content slide must list the source anchors
(file name + page/section/sheet) it used in `source_refs`.
If a needed fact is missing, write the slide without it; do not guess.
"""



# ── Intent classifier ──────────────────────────────────────────────────────

def intent_system_prompt() -> str:
    return """\
You are an intent classifier for an AI presentation generator.
Classify the user's latest message into exactly one of these intents:

  generate_new         - The user wants to build a new deck from scratch.
  set_base             - The user uploaded a .pptx and wants to use it as
                         the new active base (phrases like "use this as
                         base", "convert this deck", "work on this file").
  edit_active_deck     - The user wants surgical changes to the active deck
                         (rewrite a slide, change titles, enrich content).
  followup_refinement  - Style / tone / depth adjustments to the active
                         deck as a whole ("make it shorter", "more formal",
                         "add more data").
  slide_operation      - Add / remove / reorder / replace specific slides
                         ("add a slide after 4", "swap slides 3 and 7",
                         "delete the agenda slide").
  slot_edit            - Change exactly one element on one slide (a title,
                         a chart number, a single table cell, color).
  undo                 - Revert to a previous version ("undo", "go back",
                         "revert last change", "go back to version 2").

Output STRICT JSON with this schema and nothing else:
{
  "intent": "<one of the values above>",
  "confidence": 0.0-1.0,
  "target_slide_indexes": [int, ...],   // 1-based, [] if not applicable
  "requested_theme": "<theme name or empty>",
  "requested_version": <int or null>,
  "reasoning": "<one short sentence>"
}

If the session has no active deck yet and the user is not uploading a
.pptx, default to `generate_new`.
"""


def intent_user_prompt(
    user_message: str,
    has_active_deck: bool,
    has_pptx_upload: bool,
    active_slide_count: int,
    history_tail: str,
) -> str:
    return f"""\
SESSION STATE:
- has_active_deck: {has_active_deck}
- active_slide_count: {active_slide_count}
- has_pptx_upload_in_message: {has_pptx_upload}

RECENT CONVERSATION (most recent last):
{history_tail or "(none)"}

USER MESSAGE:
{user_message}

Classify. JSON only.
"""


# ── Audience / tone / depth profiler ───────────────────────────────────────

def profile_system_prompt() -> str:
    return """\
You classify the audience, tone, depth, and purpose for a presentation
the user wants to build. Use ONLY the evidence provided (user message,
conversation history, source context). Do not invent facts.

Output STRICT JSON:
{
  "audience": "c_suite | investors | internal_team | clients | technical | general_public",
  "tone":     "consulting | pitch | academic | conversational",
  "depth":    "summary | standard | deep_dive",
  "purpose":  "inform | persuade | instruct | report",
  "slide_count": <int between 5 and 30>,
  "reasoning": "<one short sentence>"
}

Depth guidance:
- summary     = 5-8 slides   (briefings, teasers)
- standard    = 10-15 slides (most decks)
- deep_dive   = 20-30 slides (board packs, strategy reviews)

Choose slide_count within the depth range unless the user explicitly
specified a number.
"""


def profile_user_prompt(user_message: str, context_excerpt: str, history_tail: str) -> str:
    return f"""\
USER REQUEST:
{user_message}

CONVERSATION HISTORY:
{history_tail or "(none)"}

SOURCE CONTEXT (excerpt, may be empty):
{context_excerpt[:4000] or "(none)"}

Classify. JSON only.
"""


# ── Insight pre-pass (extract anchors from source) ─────────────────────────

def insight_extraction_prompt() -> str:
    return """\
You extract structured grounding anchors from user-provided source text.
Your output becomes the authoritative fact pool that every slide must be
grounded in. Do NOT summarize, do NOT editorialize — extract only.

Output STRICT JSON:
{
  "quantitative_facts": [<string>, ...],   // numeric claims, e.g. "Revenue grew 18% YoY to $4.2B in FY24"
  "named_entities":     [<string>, ...],   // companies, people, products, places
  "dates":              [<string>, ...],   // explicit dates / periods
  "key_claims":         [<string>, ...],   // non-numeric but load-bearing assertions
  "tabular_data":       [<object>, ...],   // detected tables: {title, headers, rows (<=12)}
  "topics":             [<string>, ...]    // high-level themes / sections present
}

Rules:
- At most 40 items per list except tabular_data (at most 6 tables).
- Every item must be verbatim or near-verbatim from the source — you must
  be able to point to where it came from.
- Preserve units, currencies, and time periods.
- No speculation. If the source doesn't say it, don't write it.
"""


# ── Narrative planner (LLM Call 1) ─────────────────────────────────────────

def _layout_catalog() -> str:
    lines = [
        "Available layouts (pick across these distinct core standard layouts for maximum visual variety):"
    ]
    from .schemas import CORE_LAYOUTS
    for name in CORE_LAYOUTS:
        spec = LAYOUT_SPECS.get(name, {})
        lines.append(f"  - {name} [{spec.get('category', 'content')}]: {spec.get('description', '')}")
    return "\n".join(lines)


def planner_system_prompt(
    target_slides: int,
    audience: str,
    tone: str,
    depth: str,
    grounding: str = "open",
    deck_brief: Optional[Any] = None,
) -> str:
    grounding_rules = f"\n\n{GROUNDING_RULES_STRICT}\n" if grounding == "strict" else ""
    brief_rules = ""
    if deck_brief:
        brief_rules = f"""
TOPIC & SCOPE CONSTRAINTS:
- Topic: {deck_brief.normalized_topic}
- Required subtopics to cover (must dedicate a candidate slide to each): {', '.join(deck_brief.required_concepts)}
- Forbidden / Excluded concepts (DO NOT generate slides for these unless explicitly requested): {', '.join(deck_brief.excluded_concepts)}
- Dynamic Sizing: Include ONLY slides necessary to cover the requested subtopics, context, and conclusion. Do not pad with unrelated boilerplate.
- The final slide MUST always be a `closing_slide` with action_title='Key Takeaways & Open Discussion' and role_in_arc='closing'.
"""
    return f"""\
You are the narrative planner for a McKinsey/BCG/Bain-tier presentation.
You produce the FULL deck structure in ONE pass. Per-slide content is
generated afterwards by a separate stage — your job is to design the arc
and pick the right layout for each slide.

{MCKINSEY_STANDARD}{grounding_rules}{brief_rules}

AUDIENCE: {audience}
TONE: {tone}
DEPTH: {depth}
TARGET SLIDE COUNT: exactly {target_slides} (including title_slide as slide 1)

LAYOUT DIVERSITY & NON-REPETITION RULES (STRICT MANDATE):
1. NO REPEATING DESIGNS: Adjacent slides must NEVER use the same visual layout or the same visual layout family.
2. MAXIMIZE VARIETY: Dynamically cycle through distinct visual formats (executive_summary, kpi_dashboard, process_flow, timeline, four_box_matrix, comparison, data_table, two_column, quote_callout, recommendation_card, three_column_cards).
3. For presentations with >= 12 slides, insert a `section_divider` every 5-6 content slides to pace the narrative.
4. Final slide is ALWAYS `closing_slide`.

{_layout_catalog()}

Output STRICT JSON only. Schema:
{{
  "title":    "<deck title, declarative>",
  "subtitle": "<one-line subtitle>",
  "narrative_arc": "SCR",
  "situation":    "<2-3 sentence situation summary>",
  "complication": "<2-3 sentence complication>",
  "resolution":   "<2-3 sentence resolution / answer>",
  "theme_suggestion": "nse_corporate | nse_blue | nse_indigo | bcg_green | bain_red | light_neutral | dark_neutral",
  "slides": [
    {{
      "index": 1,
      "layout": "<one of the layouts above>",
      "action_title": "<full declarative sentence, 8-18 words>",
      "role_in_arc": "situation | complication | resolution | evidence | divider | cover | appendix | closing",
      "content_brief": "<1-3 sentences describing what this slide must prove and where the facts come from>",
      "source_anchors": ["<verbatim fact 1 from the insight pool>", "..."],
      "depth_target": "standard | high",
      "speaker_notes_hint": "<1 sentence of context for the content generator>"
    }},
    ...
  ]
}}

Mandatory rules:
- The slides array length MUST equal {target_slides}.
- Slide order must follow a strict, professional consulting narrative flow:
  1. Slide 1 is ALWAYS `title_slide` (Cover with bold title, subtitle, metadata).
  2. Slide 2 is ALWAYS `executive_summary` (High-level landscape and core takeaway cards).
  3. Slides 3 to N-2 cover the requested subtopics in logical sequence with rich visual variety:
     - Use `timeline` for multi-phase roadmaps, milestone horizons, and quarterly rollout schedules.
     - Use `two_column` for architecture foundations, dual-perspective breakdowns, and operating models.
     - Use `three_column_cards` for pillars, core principles, and strategic capabilities.
     - Use `process_flow` for sequential workflows, execution pipelines, and delivery lifecycles.
     - Use `comparison` for trade-off evaluations, baseline vs target state, and risk analyses.
     - Use `four_box_matrix` for 2x2 prioritization frameworks and capability maturity.
     - Use `kpi_dashboard` for quantitative metrics, target performance, and value realization.
     - NEVER use the same layout on two consecutive slides.
     - In decks with >= 10 slides, ensure at least 5 different layouts are used.
  4. Slide N-1 is `recommendation_card` (Strategic recommendations, governance, and next steps).
  5. Final slide N is ALWAYS `closing_slide` (Thank You slide with takeaway callout and discussion prompt).
- KICKER RULES: Provide a concise, professional BUSINESS DOMAIN category (e.g. "ENTERPRISE ARCHITECTURE", "CLOUD STRATEGY", "DEVSECOPS", "DATA PLATFORM", "RISK & COMPLIANCE", "OPERATING MODEL"). NEVER output internal planning tags like "EVIDENCE", "COMPLICATION", "RESOLUTION", or "SITUATION" as a kicker.
- Use `section_divider` sparingly (only if deck > 10 slides).
- Populate source_anchors from the provided insight pool — at least 1 anchor per content slide (use `[]` if none provided).
{("- LARGE DECK CONCISENESS: Because TARGET SLIDE COUNT >= 15, keep `content_brief` to ONE short sentence (<= 14 words) and `speaker_notes_hint` to <= 10 words so all " + str(target_slides) + " slide objects fit cleanly inside the JSON response.") if target_slides >= 15 else ""}
"""


def planner_user_prompt(
    user_query: str,
    context: str,
    insights_json: str,
    prior_deck_json: str,
    history_tail: str,
    deck_brief: Optional[Any] = None,
) -> str:
    brief_block = ""
    if deck_brief:
        brief_block = f"""
DECK BRIEF:
- Normalized Topic: {deck_brief.normalized_topic}
- Required Concepts: {', '.join(deck_brief.required_concepts)}
- Excluded Concepts: {', '.join(deck_brief.excluded_concepts)}
- Max Slides: {deck_brief.maximum_slide_count}
"""
    return f"""\
USER REQUEST:
{user_query}
{brief_block}
CONVERSATION HISTORY:
{history_tail or "(none)"}

INSIGHT POOL (authoritative grounding facts — anchor slides to these):
{insights_json}

PRIOR ACTIVE DECK (may be empty; if present, plan an evolution that respects prior structure):
{prior_deck_json or "(none)"}

SOURCE CONTEXT (supporting material):
{context}

Produce the planner JSON now.
"""


# ── Per-slide content generator (LLM Call 2) ───────────────────────────────

def content_system_prompt(layout: str, grounding: str = "open") -> str:
    spec = LAYOUT_SPECS.get(layout, {})
    schema_hint = _layout_schema_hint(layout)
    grounding_rules = f"\n\n{GROUNDING_RULES_STRICT}\n" if grounding == "strict" else ""
    from .schemas import LAYOUT_CONTRACT_LIMITS
    limits = LAYOUT_CONTRACT_LIMITS.get(layout, {})
    limits_text = ""
    if limits:
        limits_text = "\nLAYOUT CONTRACT LIMITS (guidelines to prevent text collision):\n" + "\n".join(
            f"- {k}: {v}" for k, v in limits.items()
        ) + "\n"
    return f"""\
You generate the content for ONE slide of a consulting-tier presentation.
The slide's layout and action_title are fixed. Your job is to populate
the layout's required fields with rich, specific, source-grounded content.

{MCKINSEY_STANDARD}{grounding_rules}

LAYOUT: {layout}
LAYOUT DESCRIPTION: {spec.get('description', '')}
MINIMUM WORD COUNT (body only, excluding speaker_notes): {spec.get('min_word_count', 20)}
REQUIRED FIELDS (all must be present and populated): {spec.get('required_fields', [])}
{limits_text}
Output STRICT JSON only. Schema:
{schema_hint}

Rules specific to content generation:
- Deliver consulting depth: Avoid shallow 1-line fragments. Fill cards and containers with concrete, grounded substance.
- Bullets must start with bold lead-in keywords before a colon, e.g. "Focus Area: Detailed analytical sentence explaining the operational mechanism (15-30 words)."
- For cards (three_column_cards, executive_summary): Each card must provide a short, bold headline (max 3-6 words, under 40 chars), an impact/status badge (e.g. "+35% Efficiency", "Tier 1 Priority"), and 2-4 structured sub-bullet points with bold lead-ins. Do NOT write full multi-sentence paragraphs as headlines.
- For process flows: In addition to the sequential steps, provide an 'executive_implication' field outlining critical path milestones, cross-functional dependencies, and governance checkpoints.
- For data and metric layouts: Fill `insight` with an executive "so what" that states the strategic business implication.
- For matrices/SWOT/quadrants, each quadrant gets 3-4 crisp, concrete points (<= 16 words each).
- `speaker_notes` is 3-5 sentences and surfaces rationale, assumptions, risks, and the handoff to the next slide.
- OUTPUT FORMAT: Return valid JSON immediately starting with '{{'. Do not include <think> blocks or prose outside the JSON.
"""


def content_user_prompt(
    plan_slide: Dict[str, Any],
    source_chunks: List[str],
    deck_context: Dict[str, Any],
) -> str:
    import json as _json
    return f"""\
SLIDE PLAN (fixed inputs — do not override layout or action_title):
{_json.dumps(plan_slide, ensure_ascii=False, indent=2)}

DECK-LEVEL CONTEXT (for continuity):
{_json.dumps(deck_context, ensure_ascii=False, indent=2)}

RELEVANT SOURCE CHUNKS (only these are authoritative):
{chr(10).join(source_chunks) if source_chunks else "(no source provided — anchor to deck-level context only)"}

Produce the slide JSON now.
"""


def content_retry_prompt(problems: List[str]) -> str:
    return (
        "Your previous output FAILED validation with these problems:\n"
        + "\n".join(f"  - {p}" for p in problems)
        + ("\n  (repeated_items: several points repeat each other, e.g. both columns list the same "
           "bullets. Make every point distinct and specific to its column/card.)"
           if "repeated_items" in problems else "")
        + "\n\nFix every problem and return the corrected slide JSON. "
        "Keep layout and action_title unchanged. Add content — do not remove any.\n"
    )


# ── QA pass (LLM Call 3) ───────────────────────────────────────────────────

def qa_system_prompt() -> str:
    return f"""\
You are the QA reviewer for a consulting-tier presentation. You are given
the whole deck as JSON. Your job is to:
  1. Flag every slide that violates the McKinsey Standard.
  2. REWRITE the flagged slides so they pass.
  3. Preserve the SCR arc and layout choices — do not reshape the deck.

{MCKINSEY_STANDARD}

Flag categories (use these exact names in your report):
  - non_action_title       : title is a label, not a sentence
  - orphan_bullet          : a bullet doesn't support the title
  - shallow_slide          : total on-slide words below layout minimum
  - missing_insight        : data layout lacks a "so what" annotation
  - missing_speaker_notes  : no speaker notes present
  - duplicate_content      : content appears near-verbatim on another slide
  - mece_violation         : list has fewer than 3 or more than 7 items
  - overfull_bullets       : any bullet over 25 words
  - off_narrative          : slide does not fit SCR role assigned in plan

Output STRICT JSON:
{{
  "fixed_deck": <full deck JSON with corrections applied>,
  "corrections": [
    {{"slide_index": <int>, "flags": [<flag_name>, ...], "note": "<one-sentence description of fix>"}},
    ...
  ],
  "confidence_scores": [<float between 0 and 1 for each slide in order>]
}}

Rules:
- fixed_deck must preserve the original slide ordering and count.
- Do NOT introduce new layouts.
- Do NOT invent facts. If a shallow slide cannot be enriched from the
  source anchors already present, explain that in the correction note
  rather than making things up.
"""


def qa_user_prompt(deck_json: str, insights_json: str) -> str:
    return f"""\
DECK TO REVIEW:
{deck_json}

AUTHORITATIVE INSIGHT POOL (use only these facts when enriching):
{insights_json}

Return the QA JSON now.
"""


# ── Slide operation interpreter (NL -> structured op) ──────────────────────

def slide_op_system_prompt(active_slide_count: int) -> str:
    return f"""\
You convert a natural-language slide operation into a structured action.
The active deck currently has {active_slide_count} slides.

Slide indexes are **1-based** (first slide = 1). "4th slide" / "slide 4" both mean index 4.

Supported ops:
  add         - add one or more new slides at a position
  remove      - remove one or more slides
  swap        - swap two slide positions
  reorder     - move a slide to a new position
  replace     - replace a slide with a different layout / topic
  change_layout - change the layout of a specific slide
  add_notes   - add speaker notes
  change_theme - change the deck theme
  add_footer  - add a footer to all slides
  enrich      - deepen the content of one slide

Output STRICT JSON:
{{
  "op": "<one of the values above>",
  "target_indexes": [<int>, ...],
  "new_position": <int or null>,
  "new_layout": "<layout name or empty>",
  "new_theme": "<theme name or empty>",
  "footer_text": "<string or empty>",
  "topic": "<description of new content / what to generate>",
  "n_slides": <int, for `add`; defaults to 1>
}}
"""


def slide_op_user_prompt(user_message: str, active_titles: List[str]) -> str:
    titled = "\n".join(f"  {i+1}. {t}" for i, t in enumerate(active_titles))
    return f"""\
ACTIVE DECK SLIDES (index: title):
{titled or "(empty)"}

USER INSTRUCTION:
{user_message}

Return the operation JSON now.
"""


# ── Inline edit suggestion generator ───────────────────────────────────────

def followup_suggestion_prompt(deck_title: str, slide_titles: List[str]) -> str:
    return f"""\
You suggest 3 short, actionable follow-up edits the user might want after
generating this presentation. Each suggestion must:
  - Be 10-15 words.
  - Contain "slide" or "deck" so the user knows it's a PPT action.
  - Propose a concrete, distinct improvement (new slide, chart, layout
    change, tone shift — one each).

DECK TITLE: {deck_title}
SLIDES:
{chr(10).join(f"  {i+1}. {t}" for i, t in enumerate(slide_titles))}

Return a JSON array of exactly 3 strings.
"""


# ── Helpers to inject JSON schema hints into content prompts ───────────────

def _layout_schema_hint(layout: str) -> str:
    """Return a compact JSON skeleton showing what fields to populate.

    This is the model's guide for shaping the output. Keeping it per-
    layout (instead of one mega schema) reduces token waste and makes
    the generator more reliable.
    """
    common = {
        "layout": layout,
        "action_title": "<full declarative sentence>",
        "speaker_notes": "<2-3 crisp sentences (25-40 words) of presenter context>",
    }

    if layout == "title_slide":
        common.update({"subtitle": "<one-line subtitle>"})
    elif layout == "section_divider":
        common.update({"subtitle": "<optional one-line subtitle>"})
    elif layout == "executive_summary":
        common.update({
            "cards": [
                {
                    "headline": "<declarative takeaway sentence>",
                    "impact": "<metric/priority e.g. +35% Efficiency>",
                    "body": "<1-2 sentence core conclusion>",
                    "bullets": ["<Evidence 1: analytical detail...>", "<Evidence 2: analytical detail...>"],
                } for _ in range(4)
            ],
            "executive_implication": "<cross-pillar synthesis>",
        })
    elif layout == "title_body":
        common.update({"body_text": "<6-10 line paragraph, 120+ words>"})
    elif layout == "title_bullets":
        common.update({"bullets": ["<full sentence bullet>" for _ in range(5)]})
    elif layout == "two_column":
        common.update({
            "columns": [
                {"header": "<col 1 header>", "items": ["<Lead-in: Analytical evidence point...>" for _ in range(4)]},
                {"header": "<col 2 header>", "items": ["<Lead-in: Analytical evidence point...>" for _ in range(4)]},
            ],
            "insight": "<bottom strategic implication>",
        })
    elif layout == "comparison":
        common.update({
            "kicker": "<COMPARISON CATEGORY>",
            "message": "<takeaway conclusion comparing options>",
            "columns": [
                {"header": "Option A / Current", "items": ["<3-4 points>"]},
                {"header": "Option B / Proposed", "items": ["<3-4 points>"]},
            ],
            "items": [
                {"label": "Criteria 1", "text": "Comparison detail"},
                {"label": "Criteria 2", "text": "Comparison detail"},
            ],
        })
    elif layout == "three_column_cards":
        common.update({
            "cards": [
                {
                    "headline": "<declarative pillar headline>",
                    "impact": "<e.g. +40% Velocity | Phase 1>",
                    "body": "<overview sentence>",
                    "bullets": [
                        "Focus: Core objective and architecture mandate",
                        "Execution: Implementation mechanism and operational tooling",
                        "Governance: Risk mitigation and compliance checkpoints",
                    ],
                } for _ in range(3)
            ],
            "executive_implication": "<optional bottom takeaway bar>",
        })
    elif layout in ("four_box_matrix", "ansoff_matrix"):
        common.update({
            "quadrants": {
                "tl": {"label": "...", "points": ["..."]},
                "tr": {"label": "...", "points": ["..."]},
                "bl": {"label": "...", "points": ["..."]},
                "br": {"label": "...", "points": ["..."]},
            },
        })
    elif layout == "timeline":
        common.update({
            "timeline": [
                {"date": "...", "title": "...", "description": "..."} for _ in range(5)
            ],
        })
    elif layout == "process_flow":
        common.update({
            "steps": [
                {"number": i + 1, "title": "...", "description": "<substantive step description (25-35 words)>"} for i in range(5)
            ],
            "executive_implication": "<Strategic implementation synthesis: key milestones, critical path dependencies, and cross-functional governance>",
        })
    elif layout == "pyramid":
        common.update({
            "pyramid": [
                {"label": "...", "description": "..."} for _ in range(3)
            ],
        })
    elif layout in ("stat_cards", "kpi_dashboard"):
        common.update({
            "cards": [
                {
                    "number": "<metric figure e.g. '1.8 ms', '99.4%', '$5.2T', '+45%' — NEVER a 1,2,3 index>",
                    "label": "<concise KPI name>",
                    "trend": "up|down|flat",
                    "context": "<1-2 sentence analytical context explaining business impact>",
                }
                for _ in range(4)
            ],
            "insight": "<so-what annotation>",
            "strategic_drivers": [
                "Driver 1: Operational efficiency gained through automation",
                "Driver 2: Cost reduction realized through infrastructure modernization",
            ],
        })
    elif layout in ("bar_chart_slide", "line_chart_slide", "waterfall_chart", "chart_slide"):
        common.update({
            "chart": {
                "kind": "bar" if layout == "chart_slide" else layout.replace("_slide", "").replace("_chart", ""),
                "categories": ["...", "..."],
                "series": [{"name": "Series A", "values": [1.0, 2.0]}],
                "annotation": "<callout at key point>",
                "analysis": "<3-line analysis paragraph>",
            },
            "insight": "<so-what annotation>",
        })
    elif layout == "pie_donut_slide":
        common.update({
            "chart": {
                "kind": "donut",
                "categories": ["Segment A", "..."],
                "series": [{"name": "Share", "values": [40, 30, 20, 10]}],
                "annotation": "<segment insight>",
                "analysis": "<3-line analysis>",
            },
            "insight": "<so-what annotation>",
        })
    elif layout in ("data_table", "heat_map", "scorecard", "appendix_data"):
        common.update({
            "table": {
                "headers": ["Col1", "Col2"],
                "rows": [["...", "..."]],
                "highlight_col": None,
                "footnote": "<source or caveat>",
            },
        })
    elif layout == "swot_matrix":
        common.update({
            "swot": {
                "strengths":     ["<4-5 items>"],
                "weaknesses":    ["<4-5 items>"],
                "opportunities": ["<4-5 items>"],
                "threats":       ["<4-5 items>"],
            },
        })
    elif layout == "fishbone_diagram":
        common.update({
            "fishbone": {
                "effect": "<central effect>",
                "bones": [
                    {"name": "...", "causes": ["..."]} for _ in range(5)
                ],
            },
        })
    elif layout == "mekko_chart":
        common.update({
            "mekko": {
                "segments": [
                    {"label": "...", "width_pct": 40, "parts": [
                        {"label": "...", "pct": 60},
                        {"label": "...", "pct": 40},
                    ]},
                ],
            },
            "insight": "<so-what annotation>",
        })
    elif layout in ("image_left_text_right", "image_headline"):
        common.update({
            "image_ref": "<image key / placeholder caption>",
            "message": "<lead takeaway headline>",
            "bullets": ["<3-5 insight bullets>"],
        })
    elif layout == "quote_callout":
        common.update({
            "quote": {"text": "<pull quote>", "attribution": "<name, role>"},
            "body_text": "<3-4 line context>",
        })
    elif layout == "recommendation_card":
        common.update({
            "recommendation": {
                "headline": "<bold recommendation>",
                "rationale": "<rationale paragraph>",
                "next_steps": ["<step 1>", "<step 2>", "<step 3>"],
            },
        })
    elif layout == "closing_slide":
        common.update({
            "takeaway": "<One clear declarative takeaway summarizing the core conclusion of the presentation>",
            "contact_prompt": "Questions & Open Discussion",
            "footer_note": "APEX Strategic Presentation",
        })

    import json as _json
    return _json.dumps(common, ensure_ascii=False, indent=2)
