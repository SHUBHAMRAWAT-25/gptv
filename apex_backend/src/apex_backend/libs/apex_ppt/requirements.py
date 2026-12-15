"""Carry explicit generation requirements through planning, content, and QA."""
from __future__ import annotations

import copy
import json
import math
import os
import re
from typing import Any, Dict, List

from . import llm_json
from .context import AssembledContext, InsightPool, chunk_text
from .planner import NarrativePlan

SAMPLE_LABEL = "Illustrative sample data - not actual benchmark results"
CHART_LAYOUTS = {"bar_chart_slide", "line_chart_slide", "pie_donut_slide", "waterfall_chart"}


def parse_requirements(query: str) -> Dict[str, Any]:
    def requested(pattern: str) -> bool:
        # Negated feature requests must not enable data fabrication or visuals.
        text = re.sub(r"\b(?:no|without|do not (?:use|add|invent)|don't (?:use|add|invent))\s+" + pattern,
                      "", query, flags=re.I)
        return bool(re.search(pattern, text, re.I))

    return {
        "user_query": query,
        "synthetic_data": requested(r"(?:imaginary|synthetic|fictional|hypothetical|dummy|made[- ]up|sample)\s+(?:data|numbers|metrics|figures)"),
        "charts": requested(r"\b(?:charts?|graphs?|grahs|visuali[sz]ations?)\b"),
        "images": requested(r"\b(?:images?|imge|pictures?|illustrations?|diagrams?)\b"),
    }


def prepare_sample_context(context: AssembledContext, requirements: Dict[str, Any]) -> AssembledContext:
    """Create one shared, explicitly fictional dataset, only when authorized."""
    if not requirements.get("synthetic_data"):
        return context
    result = llm_json.call_json(
        "You create explicitly fictional demonstration datasets at the user's request. "
        "Use fictional entity names and internally consistent numeric values. Never describe these as real benchmarks. "
        "Return JSON with quantitative_facts (list of strings with units), key_claims (list of strings), "
        "topics (list of strings), and tabular_data (list of objects with title, headers, rows). "
        "Provide 4 to 6 compact tables covering the metrics requested. In each table put the entity or period "
        "in the first column and JSON numbers (not quoted numeric strings) in the remaining columns. "
        "Use at least three entity rows per table, each with exactly as many cells as headers. Put units in headers. "
        "Use the same entity names across comparison tables; keep units and measurements consistent. "
        "Label all data illustrative. These are sample inputs, not factual claims.",
        requirements["user_query"], temperature=0.25, max_tokens=2600,
        fallback=None, call_site="ppt_sample_data",
    )
    tables = result.get("tabular_data") if isinstance(result, dict) else None
    if not isinstance(tables, list) or not tables:
        raise ValueError("Sample data generation failed. Check the model connection and retry; no placeholder deck was created.")
    for table in tables:
        if (not isinstance(table, dict) or not isinstance(table.get("headers"), list) or
            not isinstance(table.get("rows"), list) or not table["rows"] or
            any(not isinstance(row, list) or len(row) != len(table["headers"]) for row in table["rows"])):
            raise ValueError("The model returned incomplete sample tables. Retry generation; no placeholder deck was created.")
    if not any(_table_chart(table) for table in tables):
        raise ValueError("The sample dataset contains no numeric measurements for charts. Please retry generation.")
    pool = InsightPool(
        quantitative_facts=[f"{SAMPLE_LABEL}: {x}" for x in result.get("quantitative_facts", [])],
        key_claims=[SAMPLE_LABEL] + [str(x) for x in result.get("key_claims", [])],
        tabular_data=tables, topics=[str(x) for x in result.get("topics", [])],
    )
    # Retain uploaded facts, but keep fictional data clearly separated and first.
    for name in ("quantitative_facts", "key_claims", "tabular_data", "topics", "named_entities", "dates"):
        getattr(pool, name).extend(copy.deepcopy(getattr(context.insights, name)))
    text = SAMPLE_LABEL + "\n" + json.dumps(result, ensure_ascii=False)
    chunks = chunk_text(text, source="user_authorized_sample_data") + list(context.chunks)
    return AssembledContext(chunks=chunks, idf=context.idf, insights=pool,
                            total_chars=context.total_chars + len(text),
                            full_text_preview=text + "\n" + context.full_text_preview)


def _table_chart(table: Dict[str, Any]) -> Dict[str, Any]:
    headers, rows = table.get("headers"), table.get("rows")
    if not isinstance(headers, list) or len(headers) < 2 or not isinstance(rows, list) or len(rows) < 2:
        return {}
    if any(not isinstance(row, list) or len(row) != len(headers) for row in rows):
        return {}
    series = []
    for col in range(1, len(headers)):
        values = [row[col] for row in rows]
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in values):
            series.append({"name": str(headers[col]), "values": values})
    if not series:
        return {}
    # One unit per chart; unrelated metric columns must not share a scale.
    return {"kind": "bar", "categories": [str(row[0]) for row in rows], "series": series[:1]}


def apply_plan_requirements(plan: NarrativePlan, requirements: Dict[str, Any], context: AssembledContext) -> None:
    """Reserve requested visuals before content generation, preserving deck length."""
    tables = [t for t in context.insights.tabular_data if isinstance(t, dict) and _table_chart(t)]
    requested_charts = min(4, max(1, len(plan.slides) // 5)) if requirements.get("charts") else 0
    available = [s for s in plan.slides if s.get("layout") not in
                 CHART_LAYOUTS | {"title_slide", "executive_summary", "recommendation_card", "image_left_text_right"}]
    for feature, target, count in (
        ("charts", "bar_chart_slide", requested_charts),
        ("images", "image_left_text_right", int(bool(requirements.get("images")))),
    ):
        existing = sum(s.get("layout") in CHART_LAYOUTS if feature == "charts" else
                       s.get("layout") == target for s in plan.slides)
        for _ in range(max(0, count - existing)):
            if not available:
                raise ValueError("The requested slide count leaves too little space for the requested visuals.")
            # Visual requests constrain planning before any content is generated.
            slide = available.pop(0)
            slide["layout"] = target
            slide["content_brief"] = str(slide.get("content_brief") or "") + (
                " Show a numerical comparison with units and a business implication." if feature == "charts" else
                " Provide a supporting conceptual illustration in visual={title, nodes:[{label, description}]} and analytical bullets."
            )
    unused_tables = list(tables)
    for slide in plan.slides:
        slide["generation_request"] = dict(requirements)
        if requirements.get("synthetic_data"):
            slide["data_notice"] = SAMPLE_LABEL
        if requirements.get("synthetic_data") and slide.get("layout") in CHART_LAYOUTS and tables:
            words = set(re.findall(r"\w+", str(slide.get("action_title", "")).lower()))
            table = max(unused_tables or tables, key=lambda t: len(words & set(re.findall(r"\w+", str(t.get("title", "")).lower()))))
            if table in unused_tables:
                unused_tables.remove(table)
            # The shared dataset is the authority; per-slide calls cannot change it.
            slide["chart_data"] = _table_chart(table)
            slide["layout"] = "bar_chart_slide"
            slide["action_title"] = f"{'Illustrative ' if requirements.get('synthetic_data') else ''}{table.get('title') or 'Metric comparison'} informs the comparison of platform alternatives"
            slide["content_brief"] = str(slide.get("content_brief") or "") + " Explain this dataset: " + json.dumps(table, ensure_ascii=False)
            slide["source_anchors"] = [json.dumps(table, ensure_ascii=False)]


def finalize_content(slides: List[Dict[str, Any]], requirements: Dict[str, Any]) -> None:
    for slide in slides:
        if requirements.get("synthetic_data"):
            slide["data_notice"] = SAMPLE_LABEL
            notes = str(slide.get("speaker_notes") or "")
            if SAMPLE_LABEL not in notes:
                slide["speaker_notes"] = SAMPLE_LABEL + ". " + notes


def validate_requested_output(slides: List[Dict[str, Any]], requirements: Dict[str, Any], expected: int) -> None:
    if len(slides) != expected:
        raise ValueError(f"Generation produced {len(slides)} slides instead of the requested {expected}.")
    if any(s.get("generation_failed") for s in slides):
        raise ValueError("Slide content generation failed. Check the model connection and retry; no placeholder deck was created.")
    if requirements.get("charts") and not any(s.get("layout") in CHART_LAYOUTS and s.get("chart") for s in slides):
        raise ValueError("Generation did not produce the requested charts. Please retry.")
    def has_image(slide: Dict[str, Any]) -> bool:
        visual = slide.get("visual")
        nodes = visual.get("nodes") if isinstance(visual, dict) else None
        diagram = isinstance(nodes, list) and any(isinstance(n, dict) and n.get("label") for n in nodes)
        image_ref = slide.get("image_ref")
        return bool(diagram or (isinstance(image_ref, str) and os.path.isfile(image_ref)))

    if requirements.get("images") and not any(s.get("layout") == "image_left_text_right" and has_image(s) for s in slides):
        raise ValueError("Generation did not produce the requested supporting illustration. Please retry.")
