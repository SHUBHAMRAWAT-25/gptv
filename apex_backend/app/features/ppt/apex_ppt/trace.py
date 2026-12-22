"""
Structured trace logging for the PPT pipeline.

Every line starts with ``[PPT-TRACE]`` and a stage name so a full request can be
followed in ``logs/apex-backend.log`` with e.g.::

    Select-String -Path logs\\apex-backend.log -Pattern "PPT-TRACE"

Lines at WARNING level mean the request left the expected path (fallback plan,
stub slide, theme mismatch, renderer fallback, ...).

Set ``APEX_PPT_TRACE=0`` to silence the INFO-level lines (warnings stay).
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, Iterable, List

logger = logging.getLogger("apex_ppt.trace")


def _enabled() -> bool:
    return os.environ.get("APEX_PPT_TRACE", "1").strip().lower() not in ("0", "false", "no")


def _fmt(value: Any, limit: int = 120) -> str:
    s = str(value)
    s = " ".join(s.split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def trace(stage: str, message: str = "", **fields: Any) -> None:
    if not _enabled():
        return
    parts = " ".join(f"{k}={_fmt(v)}" for k, v in fields.items())
    logger.info("[PPT-TRACE] %-8s %s %s", stage, message, parts)


def warn(stage: str, message: str, **fields: Any) -> None:
    parts = " ".join(f"{k}={_fmt(v)}" for k, v in fields.items())
    logger.warning("[PPT-TRACE] %-8s WRONG-PATH %s %s", stage, message, parts)


# Field names the content generator is expected to fill, per layout family.
_EXPECTED_KEYS = {
    "executive_summary": ("cards",),
    "three_column_cards": ("cards",),
    "stat_cards": ("cards",),
    "title_bullets": ("bullets",),
    "image_left_text_right": ("bullets",),
    "title_body": ("body_text",),
    "two_column": ("columns",),
    "four_box_matrix": ("quadrants",),
    "ansoff_matrix": ("quadrants",),
    "swot_matrix": ("swot",),
    "timeline": ("timeline",),
    "process_flow": ("steps",),
    "pyramid": ("pyramid",),
    "bar_chart_slide": ("chart",),
    "line_chart_slide": ("chart",),
    "pie_donut_slide": ("chart",),
    "waterfall_chart": ("chart",),
    "data_table": ("table",),
    "heat_map": ("table",),
    "scorecard": ("table",),
    "appendix_data": ("table",),
    "fishbone_diagram": ("fishbone",),
    "mekko_chart": ("mekko",),
    "quote_callout": ("quote",),
    "recommendation_card": ("recommendation",),
}

_STUB_MARKERS = (
    "no data provided", "not provided", "(no content)", "content unavailable", "placeholder",
    "pending insight", "rationale pending", "pending review", "quadrant tl", "'step 1'",
)


def slide_payload_summary(slide: Dict[str, Any]) -> Dict[str, Any]:
    """Compact description of what a slide dict actually contains."""
    layout = str(slide.get("layout") or "?")
    expected = _EXPECTED_KEYS.get(layout, ())
    missing = [k for k in expected if not slide.get(k)]
    sizes: List[str] = []
    for key in expected:
        val = slide.get(key)
        if isinstance(val, (list, tuple)):
            sizes.append(f"{key}:{len(val)}")
        elif isinstance(val, dict):
            sizes.append(f"{key}:{{{','.join(list(val.keys())[:5])}}}")
        elif val:
            sizes.append(f"{key}:{len(str(val))}ch")
    blob = str({k: slide.get(k) for k in (*expected, "insight", "body_text", "subtitle")}).lower()
    looks_stub = any(m in blob for m in _STUB_MARKERS)
    return {"layout": layout, "missing": missing, "sizes": sizes, "looks_stub": looks_stub}


def log_slides(stage: str, slides: Iterable[Dict[str, Any]]) -> None:
    for i, s in enumerate(slides, start=1):
        info = slide_payload_summary(s)
        fields = dict(
            slide=i, layout=info["layout"], role=s.get("role_in_arc", ""),
            title=s.get("action_title", ""), filled=",".join(info["sizes"]) or "-",
        )
        if info["missing"] or info["looks_stub"]:
            warn(stage, "slide content missing or stub-like",
                 missing=",".join(info["missing"]) or "-", stub=info["looks_stub"], **fields)
        else:
            trace(stage, "slide", **fields)
