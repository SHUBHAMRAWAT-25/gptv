"""Text slide layouts: title, section divider, summary, bullets, columns, comparison, cards, image + text, quote, recommendation, closing.

Moved out of renderer.py unchanged; renderer.py re-imports every name here.
"""
from __future__ import annotations

import os
from typing import Any, Dict
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt
from .state import DeckState
from .themes import Theme
from app.features.ppt.apex_ppt.render_helpers import (
    _slide_master_background_visible,
    SLIDE_W,
    SLIDE_H,
    MARGIN_X,
    MARGIN_TOP,
    CONTENT_TOP,
    CONTENT_BOTTOM,
    _int_coord,
    _rgb,
    _fill_shape,
    _no_line,
    _NSE_LOGO_TOP,
    _NSE_LOGO_H,
    _is_nse_theme,
    _add_nse_wordmark,
    _add_nse_multicolor_strip,
    _render_fitted_bullets,
    _add_text_box,
    _set_background,
    _add_title_bar,
)


def _render_title_slide(slide, data: Dict[str, Any], theme: Theme, deck: DeckState) -> None:
    """Theme-aware title slide with cleanly bounded header, subtitle, date, and branding."""
    cover_bg = "#1A1F5C" if _is_nse_theme(theme) else (theme.bg_color if theme.dark_mode else theme.title_color)
    base = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, SLIDE_H)
    _fill_shape(base, cover_bg)
    _no_line(base)
    spTree = base._element.getparent()
    spTree.remove(base._element)
    spTree.insert(2, base._element)

    if not _is_nse_theme(theme):
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(1.55), Inches(1.4), Inches(0.08))
        _fill_shape(bar, theme.accent_color)
        _no_line(bar)

    title_text = str(data.get("action_title") or deck.title or "Presentation")
    _add_text_box(
        slide,
        left=Inches(0.8), top=Inches(1.85),
        width=SLIDE_W - Inches(1.6), height=Inches(1.75),
        text=title_text,
        theme=theme,
        font_name=theme.title_font,
        size_pt=theme.title_slide_title_pt,
        color_hex="#FFFFFF",
        bold=True,
        align=PP_ALIGN.LEFT,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True,
        min_size_pt=24,
    )

    subtitle = str(data.get("subtitle") or deck.subtitle or "")
    if subtitle:
        _add_text_box(
            slide,
            left=Inches(0.8), top=Inches(3.75),
            width=SLIDE_W - Inches(1.6), height=Inches(1.15),
            text=subtitle,
            theme=theme,
            font_name=theme.body_font,
            size_pt=theme.title_slide_subtitle_pt,
            color_hex="#E2E8F0",
            fit=True,
            min_size_pt=12,
        )

    from datetime import datetime, timezone
    stamp = datetime.now(timezone.utc).strftime("%B %Y")
    # Cover identity, same as the NSE Indigo cover: exchange name top-left and
    # "Prepared for <audience>" / "National Stock Exchange of India · <date>" at the
    # bottom (no internal version number). NSE themes draw their own top-left name.
    if not _is_nse_theme(theme):
        _add_text_box(
            slide,
            left=Inches(0.8), top=_NSE_LOGO_TOP,
            width=Inches(9.0), height=_NSE_LOGO_H,
            text="NATIONAL STOCK EXCHANGE OF INDIA",
            theme=theme,
            font_name=theme.body_font,
            size_pt=12,
            color_hex="#E2E8F0",
            bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
        )
    audience = str(getattr(deck, "audience", "") or "").strip()
    # Keep bottom metadata safely above NSE multicolor strip (7.02") and slide bottom (7.50")
    if audience:
        _add_text_box(
            slide,
            left=Inches(0.8), top=SLIDE_H - Inches(1.30),
            width=Inches(8.0), height=Inches(0.34),
            text=f"Prepared for {audience}",
            theme=theme,
            size_pt=13,
            color_hex="#FFFFFF",
            bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
        )
    _add_text_box(
        slide,
        left=Inches(0.8), top=SLIDE_H - Inches(0.92),
        width=Inches(8.0), height=Inches(0.32),
        text=f"National Stock Exchange of India  \u00b7  {stamp}",
        theme=theme,
        size_pt=12,
        color_hex="#CBD5E1",
        anchor=MSO_ANCHOR.MIDDLE,
    )

    if _is_nse_theme(theme):
        _add_text_box(
            slide,
            left=MARGIN_X, top=MARGIN_TOP,
            width=Inches(4.5), height=Inches(0.4),
            text="National Stock Exchange of India",
            theme=theme,
            font_name=theme.body_font,
            size_pt=12,
            color_hex="#FFFFFF",
            bold=True,
            align=PP_ALIGN.LEFT,
            anchor=MSO_ANCHOR.TOP,
        )
        _add_nse_multicolor_strip(slide, y=SLIDE_H - Inches(0.48))
        _add_nse_wordmark(
            slide,
            SLIDE_W - MARGIN_X - Inches(1.75), SLIDE_H - Inches(0.98),
            text_hex="#FFFFFF",
            theme=theme,
            mark_h=Inches(0.42),
        )


def _render_section_divider(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.accent_color)
    master_vis = _slide_master_background_visible()
    title_color = theme.title_color if master_vis else "#FFFFFF"
    subtitle_color = theme.subtitle_color if master_vis else "#FFFFFF"
    kicker = str(data.get("kicker") or "").strip().upper()
    if kicker:
        _add_text_box(
            slide,
            left=Inches(0.8), top=Inches(1.85),
            width=SLIDE_W - Inches(1.6), height=Inches(0.35),
            text=kicker,
            theme=theme,
            font_name=theme.title_font,
            size_pt=13,
            color_hex=theme.accent_color if master_vis else "#E2E8F0",
            bold=True,
            fit=True,
            min_size_pt=10,
        )
    title = str(data.get("action_title") or "Section")
    _add_text_box(
        slide,
        left=Inches(0.8), top=Inches(2.30),
        width=SLIDE_W - Inches(1.6), height=Inches(2.20),
        text=title,
        theme=theme,
        font_name=theme.title_font,
        size_pt=theme.section_divider_title_pt,
        color_hex=title_color,
        bold=True,
        align=PP_ALIGN.LEFT,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True,
        min_size_pt=22,
    )
    subtitle = str(data.get("subtitle") or "")
    if subtitle:
        _add_text_box(
            slide,
            left=Inches(0.8), top=Inches(4.70),
            width=SLIDE_W - Inches(1.6), height=Inches(1.0),
            text=subtitle,
            theme=theme,
            size_pt=theme.subtitle_pt,
            color_hex=subtitle_color,
            fit=True,
            min_size_pt=12,
        )


def _render_executive_summary(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    cards = data.get("cards") or []
    n = max(3, min(4, len(cards))) if cards else 3
    cards = (cards or [])[:n]
    while len(cards) < n:
        cards.append({"headline": "", "body": ""})

    # Top Executive Mandate Callout (Y = 1.48" to 2.16")
    callout_top = CONTENT_TOP
    callout_h = Inches(0.68)
    callout_w = SLIDE_W - 2 * MARGIN_X
    callout = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, callout_top, callout_w, callout_h)
    _fill_shape(callout, "#F8FAFC" if not theme.dark_mode else "#181A20")
    callout.line.color.rgb = _rgb(theme.accent_color)
    callout.line.width = Pt(1.2)

    # Left accent indicator bar
    c_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, callout_top, Inches(0.08), callout_h)
    _fill_shape(c_bar, theme.accent_color)
    _no_line(c_bar)

    mandate_text = str(data.get("executive_implication") or data.get("message") or data.get("insight") or "").strip()
    if not mandate_text:
        mandate_text = "Strategic Imperative: Enterprise value creation requires disciplined execution across core foundations, streamlined workflows, and robust governance guardrails."

    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.24), top=callout_top + Inches(0.06),
        width=callout_w - Inches(0.38), height=callout_h - Inches(0.12),
        text=mandate_text,
        theme=theme,
        font_name=theme.title_font, size_pt=theme.body_pt,
        color_hex=theme.title_color, bold=True,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=9,
    )

    # Pillar Breakdown Cards below (Y = 2.30" to 6.84", height = 4.54")
    gap = Inches(0.24)
    total_gap = gap * (n - 1)
    card_w = (callout_w - total_gap) / n
    card_top = Inches(2.30)
    card_h = CONTENT_BOTTOM - card_top

    for i, card in enumerate(cards):
        left = MARGIN_X + i * (card_w + gap)
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, card_top, card_w, card_h)
        _fill_shape(box, "#FFFFFF" if not theme.dark_mode else "#1B1E26")
        box.line.color.rgb = _rgb("#CBD5E1" if not theme.dark_mode else "#334155")
        box.line.width = Pt(1)

        # Card top accent bar
        top_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, card_top, card_w, Inches(0.06))
        _fill_shape(top_bar, theme.accent_color)
        _no_line(top_bar)

        tag_text = str(card.get("kicker") or card.get("tag") or f"TAKEAWAY 0{i+1}")
        _add_text_box(
            slide,
            left=left + Inches(0.16), top=card_top + Inches(0.12),
            width=card_w - Inches(0.32), height=Inches(0.22),
            text=tag_text,
            theme=theme,
            font_name=theme.title_font, size_pt=10,
            color_hex=theme.accent_color, bold=True,
            fit=True, min_size_pt=8,
        )

        headline = str(card.get("headline") or f"Takeaway {i+1}").strip()
        h_words = headline.split()
        if len(h_words) > 8:
            headline = " ".join(h_words[:8])
        if len(headline) > 55:
            headline = headline[:52].rstrip(" .,;:") + "…"

        _add_text_box(
            slide,
            left=left + Inches(0.16), top=card_top + Inches(0.36),
            width=card_w - Inches(0.32), height=Inches(0.58),
            text=headline,
            theme=theme,
            font_name=theme.title_font, size_pt=14 if n == 4 else 15,
            color_hex=theme.title_color, bold=True,
            fit=True, min_size_pt=10,
        )

        impact = str(card.get("impact") or card.get("metric") or "").strip()
        if impact:
            _add_text_box(
                slide,
                left=left + Inches(0.16), top=card_top + Inches(0.96),
                width=card_w - Inches(0.32), height=Inches(0.26),
                text=f"✦ {impact}",
                theme=theme,
                font_name=theme.title_font, size_pt=10,
                color_hex=theme.accent_color, bold=True,
                anchor=MSO_ANCHOR.MIDDLE,
                fit=True, min_size_pt=8,
            )
            body_y = card_top + Inches(1.26)
        else:
            body_y = card_top + Inches(0.98)

        raw_bullets = card.get("bullets") or []
        if not raw_bullets and card.get("body"):
            raw_bullets = [s.strip() for s in str(card.get("body")).split(". ") if s.strip()]
        if not raw_bullets:
            raw_bullets = ["Core capability aligned to target strategic objectives."]

        body_h = card_h - (body_y - card_top) - Inches(0.12)
        _render_fitted_bullets(
            slide,
            left=left + Inches(0.14), top=body_y,
            width=card_w - Inches(0.28), height=body_h,
            items=raw_bullets,
            theme=theme,
            size_pt=max(10, theme.body_pt - 1),
            min_size_pt=8,
            max_items=4,
            space_before_pt=4,
        )


def _render_title_body(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    body_text = str(data.get("body_text") or "")
    _add_text_box(
        slide,
        left=MARGIN_X, top=CONTENT_TOP,
        width=SLIDE_W - 2 * MARGIN_X,
        height=CONTENT_BOTTOM - CONTENT_TOP,
        text=body_text,
        theme=theme,
        size_pt=theme.body_pt,
        color_hex=theme.body_color,
        anchor=MSO_ANCHOR.TOP,
        fit=True,
        min_size_pt=10,
    )


def _render_title_bullets(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    bullets = [str(b) for b in (data.get("bullets") or []) if str(b).strip()]
    if not bullets:
        bullets = ["Implementation aligned to target operating model and architecture governance."]

    left_w = Inches(4.5)
    right_w = SLIDE_W - 2 * MARGIN_X - left_w - Inches(0.35)
    top = CONTENT_TOP
    height = CONTENT_BOTTOM - CONTENT_TOP

    left_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, top, left_w, height)
    _fill_shape(left_card, "#1A1F5C" if not theme.dark_mode else "#121640")
    left_card.line.color.rgb = _rgb(theme.accent_color)
    left_card.line.width = Pt(1.5)

    top_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, top, left_w, Inches(0.08))
    _fill_shape(top_bar, theme.accent_color)
    _no_line(top_bar)

    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.28), top=top + Inches(0.22),
        width=left_w - Inches(0.56), height=Inches(0.32),
        text="STRATEGIC FOCUS & IMPERATIVE",
        theme=theme,
        font_name=theme.title_font, size_pt=10,
        color_hex=theme.accent_color, bold=True,
        fit=True, min_size_pt=8,
    )
    left_headline = str(data.get("insight") or data.get("message") or "Disciplined execution and clear governance drive sustainable operational excellence.").strip()
    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.28), top=top + Inches(0.62),
        width=left_w - Inches(0.56), height=Inches(2.10),
        text=left_headline,
        theme=theme,
        font_name=theme.title_font, size_pt=17,
        color_hex="#FFFFFF", bold=True,
        fit=True, min_size_pt=11,
    )
    synthesis = str(data.get("executive_implication") or (bullets[0] if len(bullets) > 1 else "Target operating model aligns people, process, and technology to accelerate value.")).strip()
    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.28), top=top + Inches(2.85),
        width=left_w - Inches(0.56), height=height - Inches(3.05),
        text=synthesis,
        theme=theme,
        size_pt=theme.body_pt,
        color_hex="#E2E8F0",
        fit=True, min_size_pt=9,
    )

    right_left = MARGIN_X + left_w + Inches(0.35)
    right_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, right_left, top, right_w, height)
    _fill_shape(right_card, "#FFFFFF" if not theme.dark_mode else "#1B1E26")
    right_card.line.color.rgb = _rgb("#CBD5E1" if not theme.dark_mode else "#334155")
    right_card.line.width = Pt(1.2)

    r_hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, right_left, top, right_w, Inches(0.52))
    _fill_shape(r_hdr, theme.accent_color)
    _no_line(r_hdr)
    _add_text_box(
        slide,
        left=right_left + Inches(0.24), top=top + Inches(0.04),
        width=right_w - Inches(0.48), height=Inches(0.44),
        text="DETAILED EVIDENCE & OPERATIONAL PILLARS",
        theme=theme,
        font_name=theme.title_font, size_pt=14,
        color_hex="#FFFFFF", bold=True,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=10,
    )

    _render_fitted_bullets(
        slide,
        left=right_left + Inches(0.22), top=top + Inches(0.66),
        width=right_w - Inches(0.44), height=height - Inches(0.80),
        items=bullets,
        theme=theme,
        size_pt=theme.bullet_pt,
        min_size_pt=9,
        max_items=6,
        space_before_pt=6,
    )


def _render_two_column(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    columns = data.get("columns") or []
    if not columns and data.get("items"):
        raw_items = data.get("items") or []
        half = max(1, (len(raw_items) + 1) // 2)
        c1 = [f"{it.get('label')}: {it.get('text')}" if isinstance(it, dict) and it.get("label") else (it.get("text") if isinstance(it, dict) else str(it)) for it in raw_items[:half]]
        c2 = [f"{it.get('label')}: {it.get('text')}" if isinstance(it, dict) and it.get("label") else (it.get("text") if isinstance(it, dict) else str(it)) for it in raw_items[half:]]
        columns = [
            {"header": "Strategic Drivers", "items": c1},
            {"header": "Operational Scope", "items": c2},
        ]

    columns = (columns + [{}, {}])[:2]
    gap = _int_coord(Inches(0.36))
    col_width = _int_coord((SLIDE_W - 2 * MARGIN_X - gap) // 2)
    col_height = _int_coord(CONTENT_BOTTOM - CONTENT_TOP)
    colors = [theme.accent_color, getattr(theme, "secondary_accent", None) or "#1F4E79"]

    fallback_headers = ["Strategic Focus", "Implementation Scope"]
    for i, col in enumerate(columns):
        left = _int_coord(MARGIN_X + i * (col_width + gap))
        card_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, _int_coord(CONTENT_TOP), col_width, col_height)
        _fill_shape(card_box, "#FAFAFB" if not theme.dark_mode else "#181A20")
        card_box.line.color.rgb = _rgb(colors[i % len(colors)])
        card_box.line.width = Pt(1.5)

        header_box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, _int_coord(CONTENT_TOP), col_width, _int_coord(Inches(0.54)))
        _fill_shape(header_box, colors[i % len(colors)])
        _no_line(header_box)
        h_text = str(col.get("header") or fallback_headers[i % len(fallback_headers)])
        _add_text_box(
            slide,
            left=left + Inches(0.2), top=CONTENT_TOP + Inches(0.05),
            width=col_width - Inches(0.4), height=Inches(0.44),
            text=h_text,
            theme=theme,
            font_name=theme.title_font, size_pt=16,
            color_hex="#FFFFFF", bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=10,
        )
        items = [str(x) for x in (col.get("items") or []) if str(x).strip()]
        _render_fitted_bullets(
            slide,
            left=left + Inches(0.18), top=CONTENT_TOP + Inches(0.66),
            width=col_width - Inches(0.36), height=col_height - Inches(0.78),
            items=items,
            theme=theme,
            size_pt=theme.bullet_pt,
            min_size_pt=9,
            max_items=6,
            space_before_pt=5,
        )


def _render_comparison(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    message = str(data.get("message") or "").strip()
    top_start = CONTENT_TOP
    if message:
        banner = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, CONTENT_TOP, SLIDE_W - 2 * MARGIN_X, Inches(0.54))
        _fill_shape(banner, "#F5F7FA" if not theme.dark_mode else "#1B1E26")
        banner.line.color.rgb = _rgb(theme.accent_color)
        banner.line.width = Pt(1)
        _add_text_box(
            slide,
            left=MARGIN_X + Inches(0.2), top=CONTENT_TOP + Inches(0.06),
            width=SLIDE_W - 2 * MARGIN_X - Inches(0.4), height=Inches(0.42),
            text=f"Takeaway:  {message}",
            theme=theme,
            font_name=theme.title_font, size_pt=13,
            color_hex=theme.title_color, bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=9,
        )
        top_start = CONTENT_TOP + Inches(0.66)

    columns = data.get("columns") or []
    if not columns and data.get("items"):
        raw_items = data.get("items") or []
        half = max(1, (len(raw_items) + 1) // 2)
        c1 = [f"{it.get('label')}: {it.get('text')}" if isinstance(it, dict) and it.get("label") else (it.get("text") if isinstance(it, dict) else str(it)) for it in raw_items[:half]]
        c2 = [f"{it.get('label')}: {it.get('text')}" if isinstance(it, dict) and it.get("label") else (it.get("text") if isinstance(it, dict) else str(it)) for it in raw_items[half:]]
        columns = [
            {"header": "Option A / Baseline", "items": c1},
            {"header": "Option B / Target", "items": c2},
        ]

    columns = (columns + [{}, {}])[:2]
    col_width = _int_coord((SLIDE_W - 2 * MARGIN_X - Inches(0.36)) // 2)
    col_height = _int_coord(CONTENT_BOTTOM - top_start)

    colors = [theme.accent_color, getattr(theme, "secondary_accent", None) or "#1F4E79"]

    for i, col in enumerate(columns):
        left = _int_coord(MARGIN_X + i * (col_width + Inches(0.36)))
        card_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, _int_coord(top_start), col_width, col_height)
        _fill_shape(card_box, "#FAFAFB" if not theme.dark_mode else "#181A20")
        card_box.line.color.rgb = _rgb(colors[i % len(colors)])
        card_box.line.width = Pt(1.5)

        header_box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, _int_coord(top_start), col_width, _int_coord(Inches(0.54)))
        _fill_shape(header_box, colors[i % len(colors)])
        _no_line(header_box)
        _add_text_box(
            slide,
            left=left + Inches(0.2), top=top_start + Inches(0.05),
            width=col_width - Inches(0.4), height=Inches(0.44),
            text=str(col.get("header") or f"Option {chr(65+i)}"),
            theme=theme,
            font_name=theme.title_font, size_pt=16,
            color_hex="#FFFFFF", bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=10,
        )

        items = [str(x) for x in (col.get("items") or []) if str(x).strip()]
        _render_fitted_bullets(
            slide,
            left=left + Inches(0.18), top=top_start + Inches(0.66),
            width=col_width - Inches(0.36), height=col_height - Inches(0.78),
            items=items,
            theme=theme,
            size_pt=theme.bullet_pt,
            min_size_pt=9,
            max_items=6,
            space_before_pt=5,
        )


def _render_three_column_cards(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    cards = data.get("cards") or []
    if not cards and data.get("items"):
        raw_items = data.get("items") or []
        cards = [
            {
                "headline": str(it.get("label") or f"Pillar {i+1}") if isinstance(it, dict) else f"Pillar {i+1}",
                "body": str(it.get("text") or str(it)) if isinstance(it, dict) else str(it),
            }
            for i, it in enumerate(raw_items[:3])
        ]
    cards = (cards or [])[:3]
    while len(cards) < 3:
        cards.append({"headline": "", "body": ""})

    gap = _int_coord(Inches(0.32))
    width = _int_coord((SLIDE_W - 2 * MARGIN_X - 2 * gap) // 3)
    top = _int_coord(CONTENT_TOP)
    height = _int_coord(CONTENT_BOTTOM - CONTENT_TOP)

    for i, card in enumerate(cards):
        left = _int_coord(MARGIN_X + i * (width + gap))
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
        _fill_shape(box, "#FFFFFF" if not theme.dark_mode else "#1B1E26")
        box.line.color.rgb = _rgb("#CBD5E1" if not theme.dark_mode else "#334155")
        box.line.width = Pt(1.0)

        top_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, _int_coord(Inches(0.06)))
        _fill_shape(top_bar, theme.accent_color)
        _no_line(top_bar)

        tag_text = str(card.get("kicker") or card.get("tag") or f"STRATEGIC PILLAR 0{i+1}")
        _add_text_box(
            slide,
            left=left + Inches(0.18), top=top + Inches(0.14),
            width=width - Inches(0.36), height=Inches(0.22),
            text=tag_text,
            theme=theme,
            font_name=theme.title_font, size_pt=10,
            color_hex=theme.accent_color, bold=True,
            fit=True, min_size_pt=8,
        )

        headline = str(card.get("headline") or f"Pillar {i+1}").strip()
        h_words = headline.split()
        if len(h_words) > 8:
            headline = " ".join(h_words[:8])
        if len(headline) > 55:
            headline = headline[:52].rstrip(" .,;:") + "…"

        _add_text_box(
            slide,
            left=left + Inches(0.18), top=top + Inches(0.38),
            width=width - Inches(0.36), height=Inches(0.60),
            text=headline,
            theme=theme,
            font_name=theme.title_font, size_pt=15,
            color_hex=theme.title_color, bold=True,
            fit=True, min_size_pt=10,
        )

        impact_tag = str(card.get("impact") or card.get("metric") or "").strip()
        if impact_tag:
            _add_text_box(
                slide,
                left=left + Inches(0.18), top=top + Inches(1.02),
                width=width - Inches(0.36), height=Inches(0.26),
                text=f"✦ {impact_tag}",
                theme=theme,
                font_name=theme.title_font, size_pt=10,
                color_hex=theme.accent_color, bold=True,
                anchor=MSO_ANCHOR.MIDDLE,
                fit=True, min_size_pt=8,
            )
            body_start_y = top + Inches(1.34)
        else:
            body_start_y = top + Inches(1.04)

        raw_bullets = card.get("bullets") or []
        if not raw_bullets and card.get("body"):
            raw_body = str(card.get("body")).strip()
            raw_bullets = [s.strip() for s in raw_body.split(". ") if s.strip()]
        if not raw_bullets:
            raw_bullets = ["Implementation aligned to target operating model and governance."]

        body_h = height - (body_start_y - top) - Inches(0.14)
        _render_fitted_bullets(
            slide,
            left=left + Inches(0.16), top=body_start_y,
            width=width - Inches(0.32), height=body_h,
            items=raw_bullets,
            theme=theme,
            size_pt=theme.bullet_pt,
            min_size_pt=8,
            max_items=5,
            space_before_pt=4,
        )


def _render_image_left_text_right(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    img_left = MARGIN_X
    img_top = CONTENT_TOP
    img_w = Inches(5.3)
    img_h = CONTENT_BOTTOM - CONTENT_TOP

    image_ref = str(data.get("image_ref") or "").strip()
    inserted = False
    if image_ref and image_ref.lower() not in ("placeholder", "", "none"):
        try:
            if os.path.isfile(image_ref):
                slide.shapes.add_picture(image_ref, img_left, img_top, width=img_w, height=img_h)
                inserted = True
        except Exception:
            inserted = False

    if not inserted:
        panel = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, img_left, img_top, img_w, img_h)
        _fill_shape(panel, "#1A1F5C" if not theme.dark_mode else "#121640")
        panel.line.color.rgb = _rgb(theme.accent_color)
        panel.line.width = Pt(1.5)
        bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, img_left, img_top, img_w, Inches(0.08))
        _fill_shape(bar, theme.accent_color)
        _no_line(bar)
        visual_label = str(data.get("kicker") or "STRATEGIC HIGHLIGHTS").strip().upper()
        visual_msg = str(data.get("message") or (image_ref if image_ref and image_ref.lower() != "placeholder" else "") or data.get("action_title") or "Overview").strip()
        _add_text_box(
            slide,
            left=img_left + Inches(0.3), top=img_top + Inches(0.35),
            width=img_w - Inches(0.6), height=Inches(0.32),
            text=visual_label,
            theme=theme,
            font_name=theme.title_font, size_pt=10,
            color_hex=theme.accent_color, bold=True,
            fit=True, min_size_pt=8,
        )
        _add_text_box(
            slide,
            left=img_left + Inches(0.3), top=img_top + Inches(0.85),
            width=img_w - Inches(0.6), height=img_h - Inches(1.2),
            text=visual_msg,
            theme=theme,
            font_name=theme.title_font, size_pt=20,
            color_hex="#FFFFFF", bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=12,
        )

    bullets = [str(b) for b in (data.get("bullets") or []) if str(b).strip()]
    _render_fitted_bullets(
        slide,
        left=img_left + img_w + Inches(0.35),
        top=CONTENT_TOP,
        width=SLIDE_W - (img_left + img_w + Inches(0.35)) - MARGIN_X,
        height=CONTENT_BOTTOM - CONTENT_TOP,
        items=bullets,
        theme=theme,
        size_pt=theme.bullet_pt,
        min_size_pt=9,
        max_items=6,
        space_before_pt=6,
    )


def _render_quote_callout(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    q = data.get("quote") or {}
    quote_text = str(q.get("text") or "")
    attribution = str(q.get("attribution") or "")
    body_text = str(data.get("body_text") or "")

    card_w = SLIDE_W - 2 * MARGIN_X
    q_top = CONTENT_TOP
    q_h = Inches(3.05)
    q_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, q_top, card_w, q_h)
    _fill_shape(q_card, "#F8FAFC" if not theme.dark_mode else "#181A20")
    q_card.line.color.rgb = _rgb("#CBD5E1" if not theme.dark_mode else "#334155")
    q_card.line.width = Pt(1.2)

    q_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, q_top, Inches(0.10), q_h)
    _fill_shape(q_bar, theme.accent_color)
    _no_line(q_bar)

    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.24), top=q_top + Inches(0.10),
        width=Inches(0.65), height=Inches(1.0),
        text="\u201C",
        theme=theme,
        font_name=theme.title_font, size_pt=72,
        color_hex=theme.accent_color, bold=True,
    )
    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.95), top=q_top + Inches(0.22),
        width=card_w - Inches(1.25), height=Inches(2.10),
        text=quote_text,
        theme=theme,
        font_name=theme.title_font, size_pt=20,
        color_hex=theme.title_color, italic=True,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=12,
    )
    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.95), top=q_top + Inches(2.38),
        width=card_w - Inches(1.25), height=Inches(0.48),
        text=f"— {attribution}" if attribution else "",
        theme=theme,
        size_pt=theme.body_pt,
        color_hex=theme.accent_color, bold=True,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=10,
    )
    if body_text:
        ctx_top = q_top + q_h + Inches(0.20)
        ctx_h = CONTENT_BOTTOM - ctx_top
        ctx_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, ctx_top, card_w, ctx_h)
        _fill_shape(ctx_card, "#FFFFFF" if not theme.dark_mode else "#1B1E26")
        ctx_card.line.color.rgb = _rgb(theme.accent_color)
        ctx_card.line.width = Pt(1.0)
        _add_text_box(
            slide,
            left=MARGIN_X + Inches(0.25), top=ctx_top + Inches(0.14),
            width=card_w - Inches(0.50), height=ctx_h - Inches(0.28),
            text=body_text,
            theme=theme,
            size_pt=theme.body_pt, color_hex=theme.body_color,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=10,
        )


def _render_recommendation_card(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    rec = data.get("recommendation") or {}
    headline = str(rec.get("headline") or data.get("action_title") or "Recommendation")
    rationale = str(rec.get("rationale") or "")
    next_steps = [str(s) for s in (rec.get("next_steps") or []) if str(s).strip()][:4]

    top = CONTENT_TOP
    box_h = Inches(0.90)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, top, SLIDE_W - 2 * MARGIN_X, box_h)
    _fill_shape(box, theme.accent_color)
    _no_line(box)
    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.28), top=top + Inches(0.06),
        width=SLIDE_W - 2 * MARGIN_X - Inches(0.56), height=box_h - Inches(0.12),
        text=headline,
        theme=theme,
        font_name=theme.title_font, size_pt=19,
        color_hex="#FFFFFF", bold=True, anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=12,
    )

    rat_top = top + box_h + Inches(0.14)
    rat_h = Inches(1.22)
    rat_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, MARGIN_X, rat_top, SLIDE_W - 2 * MARGIN_X, rat_h)
    _fill_shape(rat_card, "#F8FAFC" if not theme.dark_mode else "#1E293B")
    rat_card.line.color.rgb = _rgb(theme.accent_color)
    rat_card.line.width = Pt(1)

    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.24), top=rat_top + Inches(0.10),
        width=SLIDE_W - 2 * MARGIN_X - Inches(0.48), height=rat_h - Inches(0.20),
        text=rationale,
        theme=theme,
        size_pt=theme.body_pt, color_hex=theme.body_color,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=9,
    )

    if next_steps:
        step_header_top = rat_top + rat_h + Inches(0.16)
        _add_text_box(
            slide,
            left=MARGIN_X, top=step_header_top,
            width=SLIDE_W - 2 * MARGIN_X, height=Inches(0.28),
            text="ACTIONABLE NEXT STEPS",
            theme=theme,
            font_name=theme.title_font, size_pt=11,
            color_hex=theme.accent_color, bold=True,
        )
        step_top = step_header_top + Inches(0.32)
        step_h = CONTENT_BOTTOM - step_top
        k = len(next_steps)
        gap = Inches(0.20)
        step_w = (SLIDE_W - 2 * MARGIN_X - (k - 1) * gap) / k
        for idx, s in enumerate(next_steps):
            s_left = MARGIN_X + idx * (step_w + gap)
            s_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, s_left, step_top, step_w, step_h)
            _fill_shape(s_box, "#FFFFFF" if not theme.dark_mode else "#181A20")
            s_box.line.color.rgb = _rgb("#CBD5E1" if not theme.dark_mode else "#334155")
            s_box.line.width = Pt(1)

            t_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, s_left, step_top, step_w, Inches(0.06))
            _fill_shape(t_bar, theme.accent_color)
            _no_line(t_bar)

            _add_text_box(
                slide,
                left=s_left + Inches(0.12), top=step_top + Inches(0.12),
                width=step_w - Inches(0.24), height=Inches(0.26),
                text=f"STEP 0{idx+1}",
                theme=theme,
                font_name=theme.title_font, size_pt=10,
                color_hex=theme.accent_color, bold=True,
            )
            _add_text_box(
                slide,
                left=s_left + Inches(0.12), top=step_top + Inches(0.42),
                width=step_w - Inches(0.24), height=step_h - Inches(0.52),
                text=s,
                theme=theme,
                size_pt=max(10, theme.body_pt - 1),
                color_hex=theme.body_color,
                fit=True, min_size_pt=8,
            )


def _render_closing_slide(slide, data: Dict[str, Any], theme: Theme) -> None:
    """Render a clean, professional closing slide with topic takeaway and discussion prompt."""
    base = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, SLIDE_H)
    is_dark = getattr(theme, "dark_mode", False) or getattr(theme, "is_dark", False)
    _fill_shape(base, "#1A1F5C" if _is_nse_theme(theme) else (theme.bg_color if is_dark else theme.title_color))
    _no_line(base)
    spTree = base._element.getparent()
    spTree.remove(base._element)
    spTree.insert(2, base._element)

    accent_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(1.75), Inches(1.2), Inches(0.08))
    _fill_shape(accent_bar, theme.accent_color)
    _no_line(accent_bar)

    raw_title = str(data.get("action_title") or "Thank You").strip()
    title_text = raw_title if any(k in raw_title.lower() for k in ("thank", "conclusion", "summary")) else "Thank You"
    _add_text_box(
        slide,
        left=Inches(0.8), top=Inches(2.00),
        width=SLIDE_W - Inches(1.6), height=Inches(1.15),
        text=title_text,
        theme=theme,
        font_name=theme.title_font,
        size_pt=34,
        color_hex="#FFFFFF",
        bold=True,
        align=PP_ALIGN.LEFT,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=22,
    )

    takeaway = str(data.get("takeaway") or data.get("message") or "").strip()
    if not takeaway or "thank" in takeaway.lower() or "key takeaways & open discussion" in takeaway.lower():
        takeaway = "Delivering strategic value through disciplined execution, clear KPIs, and responsible governance."

    card_top = Inches(3.40)
    card_h = Inches(1.65)
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.8), card_top, SLIDE_W - Inches(1.6), card_h)
    _fill_shape(card, "#FFFFFF")
    _no_line(card)

    _add_text_box(
        slide,
        left=Inches(1.2), top=card_top + Inches(0.18),
        width=SLIDE_W - Inches(2.4), height=Inches(0.34),
        text="KEY TAKEAWAY",
        theme=theme,
        font_name=theme.title_font,
        size_pt=11,
        color_hex=theme.accent_color,
        bold=True,
    )

    _add_text_box(
        slide,
        left=Inches(1.2), top=card_top + Inches(0.54),
        width=SLIDE_W - Inches(2.4), height=card_h - Inches(0.70),
        text=takeaway,
        theme=theme,
        font_name=theme.body_font,
        size_pt=17,
        color_hex="#1E293B",
        bold=False,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=11,
    )

    contact_prompt = str(data.get("contact_prompt") or "Questions & Open Discussion").strip()
    _add_text_box(
        slide,
        left=Inches(0.8), top=Inches(5.35),
        width=SLIDE_W - Inches(1.6), height=Inches(0.55),
        text=contact_prompt,
        theme=theme,
        font_name=theme.body_font,
        size_pt=16,
        color_hex="#E2E8F0",
        fit=True, min_size_pt=11,
    )

    footer = str(data.get("footer_note") or "APEX Strategic Presentation").strip()
    _add_text_box(
        slide,
        left=Inches(0.8), top=SLIDE_H - Inches(0.36),
        width=Inches(6.0), height=Inches(0.28),
        text=footer,
        theme=theme,
        font_name=theme.body_font,
        size_pt=10,
        color_hex="#94A3B8",
        anchor=MSO_ANCHOR.MIDDLE,
    )
