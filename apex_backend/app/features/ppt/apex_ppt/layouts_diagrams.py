"""Diagram slide layouts: matrices, timeline, process flow, pyramid, stat cards, fishbone.

Moved out of renderer.py unchanged; renderer.py re-imports every name here.
"""
from __future__ import annotations

from typing import Any, Dict, Optional
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt
from .themes import Theme
from app.features.ppt.apex_ppt.render_helpers import (
    SLIDE_W,
    MARGIN_X,
    CONTENT_TOP,
    CONTENT_BOTTOM,
    _int_coord,
    _rgb,
    _fill_shape,
    _no_line,
    _render_fitted_bullets,
    _add_text_box,
    _set_background,
    _add_title_bar,
)


def _render_four_box_matrix(slide, data: Dict[str, Any], theme: Theme, *, labels_override: Optional[Dict[str, str]] = None) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    quadrants = data.get("quadrants") or {}
    area_top = CONTENT_TOP
    area_height = CONTENT_BOTTOM - area_top
    area_left = MARGIN_X
    area_width = SLIDE_W - 2 * MARGIN_X

    q_gap = Inches(0.14)
    w = (area_width - q_gap) / 2
    h = (area_height - q_gap) / 2
    positions = {
        "tl": (area_left, area_top),
        "tr": (area_left + w + q_gap, area_top),
        "bl": (area_left, area_top + h + q_gap),
        "br": (area_left + w + q_gap, area_top + h + q_gap),
    }
    tints = {
        "tl": "#E8F1FA", "tr": "#FDF2E9", "bl": "#EAF7EF", "br": "#FCEEEE",
    }
    if theme.dark_mode:
        tints = {"tl": "#1C2530", "tr": "#2A1F1C", "bl": "#1E2A23", "br": "#2A1C1C"}

    for key in ("tl", "tr", "bl", "br"):
        left, top = positions[key]
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, w, h)
        _fill_shape(box, tints[key])
        box.line.color.rgb = _rgb(theme.accent_color)
        box.line.width = Pt(1)

        q = quadrants.get(key) or {}
        label_text = str(q.get("label") or (labels_override or {}).get(key) or key.upper())
        _add_text_box(
            slide,
            left=left + Inches(0.18), top=top + Inches(0.12),
            width=w - Inches(0.36), height=Inches(0.38),
            text=label_text,
            theme=theme,
            font_name=theme.title_font, size_pt=15,
            color_hex=theme.accent_color, bold=True,
            fit=True, min_size_pt=10,
        )
        points = [str(p) for p in (q.get("points") or []) if str(p).strip()]
        _render_fitted_bullets(
            slide,
            left=left + Inches(0.18), top=top + Inches(0.54),
            width=w - Inches(0.36), height=h - Inches(0.64),
            items=points,
            theme=theme,
            size_pt=max(10, theme.body_pt - 1),
            min_size_pt=8,
            max_items=4,
            space_before_pt=3,
        )


def _render_ansoff_matrix(slide, data: Dict[str, Any], theme: Theme) -> None:
    _render_four_box_matrix(slide, data, theme, labels_override={
        "tl": "Market Penetration",
        "tr": "Product Development",
        "bl": "Market Development",
        "br": "Diversification",
    })


def _render_swot_matrix(slide, data: Dict[str, Any], theme: Theme) -> None:
    # Adapt swot dict into quadrants dict and reuse four_box_matrix.
    swot = data.get("swot") or {}
    quadrants = {
        "tl": {"label": "Strengths",     "points": swot.get("strengths") or []},
        "tr": {"label": "Weaknesses",    "points": swot.get("weaknesses") or []},
        "bl": {"label": "Opportunities", "points": swot.get("opportunities") or []},
        "br": {"label": "Threats",       "points": swot.get("threats") or []},
    }
    _render_four_box_matrix(slide, {"action_title": data.get("action_title", ""), "quadrants": quadrants}, theme)


def _render_timeline(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    items = (data.get("timeline") or [])[:6]
    if not items and data.get("items"):
        raw = data.get("items") or []
        items = [
            {
                "date": str(it.get("value") or f"Phase {i+1}"),
                "title": str(it.get("label") or f"Milestone {i+1}"),
                "description": str(it.get("text") or str(it)),
            }
            for i, it in enumerate(raw[:4])
        ]
    if not items:
        return
    n = len(items)
    gap = Inches(0.22)
    avail_w = SLIDE_W - 2 * MARGIN_X
    col_w = (avail_w - gap * (n - 1)) / n

    # Timeline horizontal axis at Y = 2.40" (safely clear of 1.36" title bar)
    axis_y = Inches(2.40)
    axis = slide.shapes.add_connector(1, MARGIN_X, axis_y, SLIDE_W - MARGIN_X, axis_y)
    axis.line.color.rgb = _rgb(theme.accent_color)
    axis.line.width = Pt(2)

    card_top = Inches(2.62)
    card_h = Inches(2.46)

    for i, m in enumerate(items):
        cx = MARGIN_X + i * (col_w + gap) + col_w / 2
        col_left = MARGIN_X + i * (col_w + gap)

        node_r = Inches(0.28)
        node = slide.shapes.add_shape(MSO_SHAPE.OVAL, cx - node_r / 2, axis_y - node_r / 2, node_r, node_r)
        _fill_shape(node, theme.accent_color)
        _no_line(node)
        _add_text_box(
            slide,
            left=cx - node_r / 2, top=axis_y - node_r / 2,
            width=node_r, height=node_r,
            text=str(i + 1),
            theme=theme,
            font_name=theme.title_font, size_pt=9,
            color_hex="#FFFFFF", bold=True,
            align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
        )

        # Header above node: Date/Phase pill + Milestone Title (Y = 1.48" to 2.24")
        date_text = str(m.get("date") or f"Phase {i+1}").strip()
        title_text = str(m.get("title") or f"Milestone {i+1}").strip()
        pill_w = min(col_w, Inches(2.2))
        pill_x = cx - pill_w / 2
        pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, pill_x, CONTENT_TOP, pill_w, Inches(0.28))
        _fill_shape(pill, theme.accent_color)
        _no_line(pill)
        _add_text_box(
            slide,
            left=pill_x + Inches(0.06), top=CONTENT_TOP,
            width=pill_w - Inches(0.12), height=Inches(0.28),
            text=date_text.upper(),
            theme=theme,
            font_name=theme.title_font, size_pt=9,
            color_hex="#FFFFFF", bold=True,
            align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=7,
        )
        _add_text_box(
            slide,
            left=col_left, top=Inches(1.80),
            width=col_w, height=Inches(0.44),
            text=title_text,
            theme=theme,
            font_name=theme.title_font, size_pt=13,
            color_hex=theme.title_color, bold=True,
            align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=9,
        )

        # Deliverables Card below axis (Y = 2.62" to 5.08")
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, col_left, card_top, col_w, card_h)
        _fill_shape(card, "#FFFFFF" if not theme.dark_mode else "#1B1E26")
        card.line.color.rgb = _rgb("#CBD5E1" if not theme.dark_mode else "#334155")
        card.line.width = Pt(1)

        c_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, col_left, card_top, col_w, Inches(0.05))
        _fill_shape(c_bar, theme.accent_color)
        _no_line(c_bar)

        desc = str(m.get("description") or "").strip()
        desc_parts = [p.strip() for p in desc.split(". ") if p.strip()] or [
            "Key milestone delivery aligned to strategic roadmap objectives."
        ]
        _render_fitted_bullets(
            slide,
            left=col_left + Inches(0.12), top=card_top + Inches(0.12),
            width=col_w - Inches(0.24), height=card_h - Inches(0.22),
            items=desc_parts,
            theme=theme,
            size_pt=max(10, theme.body_pt - 1),
            min_size_pt=8,
            max_items=3,
            space_before_pt=4,
        )

    # Bottom Strategic Governance & Dependency Strip (Y = 5.24" to 6.84")
    t2_left = MARGIN_X
    t2_top = Inches(5.24)
    t2_w = avail_w
    t2_h = CONTENT_BOTTOM - t2_top
    t2_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, t2_left, t2_top, t2_w, t2_h)
    _fill_shape(t2_box, "#F8FAFC" if not theme.dark_mode else "#181A20")
    t2_box.line.color.rgb = _rgb(theme.accent_color)
    t2_box.line.width = Pt(1.2)

    pill_label_w = Inches(3.2)
    t2_pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, t2_left + Inches(0.20), t2_top + Inches(0.16), pill_label_w, Inches(0.34))
    _fill_shape(t2_pill, theme.accent_color)
    _no_line(t2_pill)
    _add_text_box(
        slide,
        left=t2_left + Inches(0.20), top=t2_top + Inches(0.16),
        width=pill_label_w, height=Inches(0.34),
        text="ROADMAP GOVERNANCE & GATES",
        theme=theme,
        font_name=theme.title_font, size_pt=10,
        color_hex="#FFFFFF", bold=True,
        align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=8,
    )

    implication = str(data.get("executive_implication") or data.get("message") or "").strip()
    if not implication:
        implication = "Cross-phase progression enforces automated staging gates, compliance checkpoints, and baseline readiness reviews before each release."
    _add_text_box(
        slide,
        left=t2_left + pill_label_w + Inches(0.35), top=t2_top + Inches(0.10),
        width=t2_w - pill_label_w - Inches(0.55), height=t2_h - Inches(0.20),
        text=implication,
        theme=theme,
        size_pt=theme.body_pt,
        color_hex=theme.body_color,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=9,
    )


def _render_process_flow(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    steps = data.get("steps") or []
    if not steps and data.get("items"):
        raw_items = data.get("items") or []
        steps = [
            {
                "number": i + 1,
                "title": str(it.get("label") or f"Step {i+1}") if isinstance(it, dict) else f"Step {i+1}",
                "description": str(it.get("text") or str(it)) if isinstance(it, dict) else str(it),
            }
            for i, it in enumerate(raw_items[:5])
        ]
    steps = (steps or [])[:5]
    if not steps:
        return
    n = len(steps)
    gap = _int_coord(Inches(0.22))
    width = _int_coord((SLIDE_W - 2 * MARGIN_X - gap * (n - 1)) // n)
    top = _int_coord(CONTENT_TOP)
    t1_h = _int_coord(Inches(3.22))

    for i, step in enumerate(steps):
        left = _int_coord(MARGIN_X + i * (width + gap))

        step_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, t1_h)
        _fill_shape(step_card, "#FFFFFF" if not theme.dark_mode else "#1B1E26")
        step_card.line.color.rgb = _rgb("#CBD5E1" if not theme.dark_mode else "#334155")
        step_card.line.width = Pt(1)

        h_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, _int_coord(Inches(0.56)))
        _fill_shape(h_bar, theme.accent_color)
        _no_line(h_bar)

        step_num = f"0{int(step.get('number') or (i+1))}"
        step_title = str(step.get('title') or f"Step {i+1}").strip()
        _add_text_box(
            slide,
            left=left + Inches(0.10), top=top + Inches(0.05),
            width=width - Inches(0.20), height=Inches(0.46),
            text=f"{step_num}  {step_title}",
            theme=theme,
            font_name=theme.title_font, size_pt=12,
            color_hex="#FFFFFF", bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=8,
        )

        card_body_top = top + Inches(0.64)
        card_body_h = t1_h - Inches(0.74)
        desc = str(step.get("description") or "").strip()
        desc_parts = [p.strip() for p in desc.split(". ") if p.strip()]
        if len(desc_parts) >= 2 and len(desc) > 50:
            _render_fitted_bullets(
                slide,
                left=left + Inches(0.10), top=card_body_top,
                width=width - Inches(0.20), height=card_body_h,
                items=desc_parts[:3],
                theme=theme,
                size_pt=max(10, theme.body_pt - 1),
                min_size_pt=8,
                max_items=3,
                space_before_pt=3,
            )
        else:
            _add_text_box(
                slide,
                left=left + Inches(0.10), top=card_body_top,
                width=width - Inches(0.20), height=card_body_h,
                text=desc,
                theme=theme,
                size_pt=max(10, theme.body_pt - 1),
                color_hex=theme.body_color,
                fit=True, min_size_pt=8,
            )

        if i < n - 1:
            arrow_left = left + width + Inches(0.02)
            _add_text_box(
                slide,
                left=arrow_left, top=top + Inches(0.10),
                width=Inches(0.18), height=Inches(0.35),
                text="→",
                theme=theme,
                font_name=theme.title_font, size_pt=14,
                color_hex=theme.accent_color, bold=True,
                align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
            )

    # Tier 2: Strategic Implementation & Governance Container (4.88" to 6.84")
    t2_left = MARGIN_X
    t2_top = Inches(4.88)
    t2_width = SLIDE_W - 2 * MARGIN_X
    t2_height = CONTENT_BOTTOM - t2_top

    t2_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, t2_left, t2_top, t2_width, t2_height)
    _fill_shape(t2_box, "#F8FAFC" if not theme.dark_mode else "#181A20")
    t2_box.line.color.rgb = _rgb(theme.accent_color)
    t2_box.line.width = Pt(1.2)

    t2_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, t2_left, t2_top, t2_width, Inches(0.06))
    _fill_shape(t2_bar, theme.accent_color)
    _no_line(t2_bar)

    implication = str(data.get("executive_implication") or data.get("implication") or data.get("message") or "").strip()
    imp_lower = implication.lower()

    if "governance" in imp_lower or "compliance" in imp_lower:
        pill_text = "GOVERNANCE & COMPLIANCE GUARDRAIL"
    elif "risk" in imp_lower or "security" in imp_lower:
        pill_text = "RISK MITIGATION & CONTROLS"
    elif "milestone" in imp_lower or "schedule" in imp_lower or "phase" in imp_lower:
        pill_text = "CRITICAL PATH & MILESTONES"
    else:
        pill_text = "EXECUTION & CRITICAL PATH"

    pill_w = Inches(3.4)
    pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, t2_left + Inches(0.2), t2_top + Inches(0.18), pill_w, Inches(0.36))
    _fill_shape(pill, theme.accent_color)
    _no_line(pill)
    _add_text_box(
        slide,
        left=t2_left + Inches(0.2), top=t2_top + Inches(0.18),
        width=pill_w, height=Inches(0.36),
        text=pill_text,
        theme=theme,
        font_name=theme.title_font, size_pt=10,
        color_hex="#FFFFFF", bold=True,
        align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=8,
    )

    if not implication:
        step_1_title = steps[0].get('title', 'Phase 1')
        step_n_title = steps[-1].get('title', f'Phase {n}')
        implication = f"Sequential progression from {step_1_title} through {step_n_title} enforces disciplined verification, cross-functional milestone reviews, and operational readiness."

    _add_text_box(
        slide,
        left=t2_left + pill_w + Inches(0.35), top=t2_top + Inches(0.12),
        width=t2_width - pill_w - Inches(0.55), height=t2_height - Inches(0.24),
        text=implication,
        theme=theme,
        size_pt=theme.body_pt,
        color_hex=theme.body_color,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=9,
    )


def _render_pyramid(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    tiers = (data.get("pyramid") or [])[:4]
    if not tiers:
        return
    n = len(tiers)

    # Render stacked trapezoids on the left/center-left so descriptions on right never overlap.
    area_top = _int_coord(CONTENT_TOP + Inches(0.15))
    area_height = _int_coord(CONTENT_BOTTOM - area_top - Inches(0.15))
    tier_h = _int_coord(area_height // n)
    max_width = _int_coord(Inches(6.6))
    min_width = _int_coord(Inches(2.4))
    center_x = _int_coord(MARGIN_X + max_width // 2)
    desc_left = _int_coord(MARGIN_X + max_width + Inches(0.35))
    desc_width = _int_coord(SLIDE_W - MARGIN_X - desc_left)

    for i, tier in enumerate(tiers):
        frac = (i + 1) / n
        w = _int_coord(min_width + (max_width - min_width) * frac)
        left = _int_coord(center_x - w // 2)
        top = _int_coord(area_top + i * tier_h)
        h_box = _int_coord(tier_h - Inches(0.08))
        shape = slide.shapes.add_shape(MSO_SHAPE.TRAPEZOID, left, top, w, h_box)
        fill_hex = theme.data_palette[i % len(theme.data_palette)]
        _fill_shape(shape, fill_hex)
        _no_line(shape)

        _add_text_box(
            slide,
            left=left + Inches(0.12), top=top + Inches(0.04),
            width=w - Inches(0.24), height=h_box - Inches(0.08),
            text=f"{str(tier.get('label') or f'Tier {i+1}')}",
            theme=theme,
            font_name=theme.title_font, size_pt=15,
            color_hex="#FFFFFF", bold=True, align=PP_ALIGN.CENTER,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=10,
        )
        desc = str(tier.get("description") or "").strip()
        if desc:
            _add_text_box(
                slide,
                left=desc_left, top=top + Inches(0.06),
                width=desc_width, height=h_box - Inches(0.12),
                text=desc,
                theme=theme,
                size_pt=theme.body_pt,
                color_hex=theme.body_color,
                anchor=MSO_ANCHOR.MIDDLE,
                fit=True, min_size_pt=9,
            )


def _render_stat_cards(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    cards = data.get("cards") or []
    if not cards and data.get("items"):
        raw_items = data.get("items") or []
        cards = [
            {
                "number": str(it.get("value") or "—") if isinstance(it, dict) else "—",
                "label": str(it.get("label") or f"Metric {i+1}") if isinstance(it, dict) else f"Metric {i+1}",
                "trend": "flat",
                "context": str(it.get("text") or str(it)) if isinstance(it, dict) else str(it),
            }
            for i, it in enumerate(raw_items[:5])
        ]
    cards = (cards or [])[:4]
    if not cards:
        return
    n = len(cards)
    gap = Inches(0.22)
    avail_w = SLIDE_W - 2 * MARGIN_X
    width = (avail_w - gap * (n - 1)) / n
    top = CONTENT_TOP
    t1_height = Inches(3.22)

    trend_glyph = {"up": "▲", "down": "▼", "flat": "—"}

    # Tier 1: Stat Cards (1.48" to 4.70")
    for i, c in enumerate(cards):
        left = MARGIN_X + i * (width + gap)
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, t1_height)
        _fill_shape(box, "#FFFFFF" if not theme.dark_mode else "#1B1E26")
        box.line.color.rgb = _rgb("#CBD5E1" if not theme.dark_mode else "#334155")
        box.line.width = Pt(1.0)

        stat_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, Inches(0.06))
        _fill_shape(stat_bar, theme.accent_color)
        _no_line(stat_bar)

        _add_text_box(
            slide,
            left=left + Inches(0.16), top=top + Inches(0.14),
            width=width - Inches(0.32), height=Inches(0.92),
            text=str(c.get("number") or "—"),
            theme=theme,
            font_name=theme.title_font, size_pt=min(theme.stat_number_pt, 36),
            color_hex=theme.title_color, bold=True,
            align=PP_ALIGN.LEFT,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True,
            min_size_pt=18,
        )
        trend = str(c.get("trend") or "flat").lower()
        trend_color = theme.accent_color if trend == "up" else (
            "#CC3333" if trend == "down" else theme.muted_color
        )
        _add_text_box(
            slide,
            left=left + Inches(0.16), top=top + Inches(1.10),
            width=width - Inches(0.32), height=Inches(0.54),
            text=f"{trend_glyph.get(trend, '—')}  {str(c.get('label') or '')}",
            theme=theme,
            size_pt=min(theme.subtitle_pt, 14),
            color_hex=trend_color, bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True,
            min_size_pt=9,
        )
        _add_text_box(
            slide,
            left=left + Inches(0.16), top=top + Inches(1.70),
            width=width - Inches(0.32), height=t1_height - Inches(1.82),
            text=str(c.get("context") or ""),
            theme=theme,
            size_pt=max(10, theme.body_pt - 1),
            color_hex=theme.body_color,
            fit=True,
            min_size_pt=8,
        )

    # Tier 2: Performance Synthesis & Strategic Drivers Panel (4.88" to 6.84")
    t2_left = MARGIN_X
    t2_top = Inches(4.88)
    t2_width = avail_w
    t2_height = CONTENT_BOTTOM - t2_top

    t2_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, t2_left, t2_top, t2_width, t2_height)
    _fill_shape(t2_box, "#F8FAFC" if not theme.dark_mode else "#181A20")
    t2_box.line.color.rgb = _rgb(theme.accent_color)
    t2_box.line.width = Pt(1.2)

    t2_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, t2_left, t2_top, t2_width, Inches(0.06))
    _fill_shape(t2_bar, theme.accent_color)
    _no_line(t2_bar)

    pill_w = Inches(3.40)
    pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, t2_left + Inches(0.20), t2_top + Inches(0.18), pill_w, Inches(0.36))
    _fill_shape(pill, theme.accent_color)
    _no_line(pill)
    _add_text_box(
        slide,
        left=t2_left + Inches(0.20), top=t2_top + Inches(0.18),
        width=pill_w, height=Inches(0.36),
        text="STRATEGIC PERFORMANCE DRIVERS",
        theme=theme,
        font_name=theme.title_font, size_pt=10,
        color_hex="#FFFFFF", bold=True,
        align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=8,
    )

    content_left = t2_left + pill_w + Inches(0.32)
    content_w = t2_width - pill_w - Inches(0.52)
    content_h = t2_height - Inches(0.24)
    content_top = t2_top + Inches(0.12)

    drivers = data.get("strategic_drivers") or []
    insight = str(data.get("insight") or data.get("message") or data.get("executive_implication") or "").strip()

    if isinstance(drivers, list) and len(drivers) >= 2:
        col_w = (content_w - Inches(0.28)) / 2
        for d_idx, d_text in enumerate(drivers[:2]):
            d_left = content_left + d_idx * (col_w + Inches(0.28))
            _render_fitted_bullets(
                slide,
                left=d_left, top=content_top,
                width=col_w, height=content_h,
                items=[str(d_text)],
                theme=theme,
                size_pt=max(10, theme.body_pt - 1),
                min_size_pt=8,
                max_items=2,
            )
    elif drivers:
        d_text = str(drivers[0] if isinstance(drivers, list) else drivers)
        if insight:
            d_text = f"{d_text}. {insight}"
        _add_text_box(
            slide,
            left=content_left, top=content_top,
            width=content_w, height=content_h,
            text=d_text,
            theme=theme,
            size_pt=theme.body_pt,
            color_hex=theme.body_color,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=9,
        )
    else:
        if not insight:
            insight = "Analytical Takeaway: Observed metric trajectory validates operating momentum while capital allocation and risk controls remain within target bands."
        parts = [p.strip() for p in insight.split(". ") if p.strip()]
        if len(parts) >= 2:
            _render_fitted_bullets(
                slide,
                left=content_left, top=content_top,
                width=content_w, height=content_h,
                items=parts[:3],
                theme=theme,
                size_pt=max(10, theme.body_pt - 1),
                min_size_pt=8,
                max_items=3,
            )
        else:
            _add_text_box(
                slide,
                left=content_left, top=content_top,
                width=content_w, height=content_h,
                text=insight,
                theme=theme,
                size_pt=theme.body_pt,
                color_hex=theme.body_color,
                anchor=MSO_ANCHOR.MIDDLE,
                fit=True, min_size_pt=9,
            )


def _render_fishbone_diagram(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    fb = data.get("fishbone") or {}
    effect = str(fb.get("effect") or "Outcome")
    bones = (fb.get("bones") or [])[:6]

    spine_y = _int_coord(CONTENT_TOP + Inches(2.55))
    spine_left = _int_coord(MARGIN_X)
    spine_right = _int_coord(SLIDE_W - MARGIN_X - Inches(2.6))
    spine = slide.shapes.add_connector(1, spine_left, spine_y, spine_right, spine_y)
    spine.line.color.rgb = _rgb(theme.accent_color)
    spine.line.width = Pt(3)

    head = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        spine_right, spine_y - _int_coord(Inches(0.6)),
        _int_coord(Inches(2.4)), _int_coord(Inches(1.2)),
    )
    _fill_shape(head, theme.accent_color)
    _no_line(head)
    _add_text_box(
        slide,
        left=spine_right + Inches(0.1), top=spine_y - Inches(0.55),
        width=Inches(2.2), height=Inches(1.1),
        text=effect,
        theme=theme,
        font_name=theme.title_font, size_pt=14,
        color_hex="#FFFFFF", bold=True, align=PP_ALIGN.CENTER,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=10,
    )

    if not bones:
        return
    n = len(bones)
    step = int((spine_right - spine_left) // (n + 1))
    for i, bone in enumerate(bones):
        above = i % 2 == 0
        x_tip = _int_coord(spine_left + step * (i + 1))
        x_base = _int_coord(x_tip + Inches(0.5))
        y_tip = spine_y
        y_base = _int_coord(spine_y - Inches(1.5) if above else spine_y + Inches(1.5))
        line = slide.shapes.add_connector(1, x_tip, y_tip, x_base, y_base)
        line.line.color.rgb = _rgb(theme.subtitle_color)
        line.line.width = Pt(1.5)
        lbl_top = _int_coord(CONTENT_TOP + Inches(0.05)) if above else _int_coord(y_base + Inches(0.05))
        _add_text_box(
            slide,
            left=max(MARGIN_X, x_base - Inches(0.9)), top=lbl_top,
            width=Inches(2.2), height=Inches(0.32),
            text=str(bone.get("name") or f"Cause {i+1}"),
            theme=theme,
            font_name=theme.title_font, size_pt=12,
            color_hex=theme.title_color, bold=True,
            fit=True, min_size_pt=9,
        )
        causes = [str(c) for c in (bone.get("causes") or []) if str(c).strip()][:3]
        if causes:
            c_top = _int_coord(lbl_top + Inches(0.34))
            _render_fitted_bullets(
                slide,
                left=max(MARGIN_X, x_base - Inches(0.9)), top=c_top,
                width=Inches(2.2), height=Inches(0.85),
                items=causes,
                theme=theme,
                size_pt=theme.caption_pt,
                min_size_pt=8,
                max_items=3,
                space_before_pt=2,
            )
