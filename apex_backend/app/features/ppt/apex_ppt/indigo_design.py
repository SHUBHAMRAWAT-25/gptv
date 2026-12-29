"""
NSE Indigo design system — slide chrome and layout renderers modelled on the
NSE reference decks (AI Program, ADM-HOD status, Advisory Partner Evaluation).

Visual grammar:
  - Content slides: white canvas, orange uppercase kicker, 27pt Poppins indigo
    action title, 9pt grey footer (deck label · Confidential · page number).
  - Cover / divider / crux / recommendation slides: deep indigo canvas with a
    lighter indigo top band and a short orange accent bar.
  - Components: rounded white cards with lavender border, indigo number
    badges, teal / purple header strips, orange pills, lavender callouts.

Used by ``renderer.render_deck`` whenever ``theme.design == "indigo"``.
"""
from __future__ import annotations

import math
import re
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from . import renderer as _r
from .state import DeckState
from .themes import Theme

INDIGO = "#302565"
INDIGO_DEEP = "#241C4D"
INDIGO_CARD = "#342A57"
INK = "#2A2440"
ORANGE = "#E66F25"
TEAL = "#1E6470"
PURPLE = "#5B3E8C"
RED = "#E31D26"
AMBER = "#ECAE0E"
PAGE = "#F1F2FB"               # slide background; same as the theme bg_color
LAVENDER = "#C6CBEC"           # rounded content boxes; same as the theme card_color
LAVENDER_2 = "#E6E8F7"
BORDER = "#A9B0DE"
MUTED = "#6E687F"
ON_DARK_BODY = "#DDD7EF"
ON_DARK_LEAD = "#CFC8E8"
ON_DARK_MUTED = "#9E97BE"
ON_DARK_KICKER = "#C9C2E4"
DECISION_INK = "#3A1E08"

CARD_ACCENTS = (TEAL, PURPLE, ORANGE, INDIGO)

LEFT = Inches(0.55)
CONTENT_W = Inches(12.23)
BODY_TOP = Inches(1.6)
BODY_BOTTOM = Inches(6.9)
FOOTER_Y = Inches(7.1)
COL_W = Inches(5.92)
COL_GAP = Inches(0.39)

DARK_LAYOUTS = frozenset({"title_slide", "section_divider", "quote_callout", "recommendation_card"})

_slide_ctx: ContextVar[Dict[str, Any]] = ContextVar("apex_ppt_indigo_slide", default={})


def is_indigo(theme: Theme) -> bool:
    return getattr(theme, "design", "") == "indigo"


def set_slide_context(data: Dict[str, Any]):
    return _slide_ctx.set(dict(data or {}))


def reset_slide_context(token) -> None:
    _slide_ctx.reset(token)


# ── Kicker labels ─────────────────────────────────────────────────────────

_LAYOUT_KICKERS = {
    "executive_summary": "EXECUTIVE SUMMARY",
    "swot_matrix": "SWOT ANALYSIS",
    "ansoff_matrix": "GROWTH OPTIONS",
    "scorecard": "SCORECARD",
    "heat_map": "HEAT MAP",
    "data_table": "AT A GLANCE",
    "appendix_data": "APPENDIX",
    "timeline": "ROADMAP",
    "process_flow": "HOW IT WORKS",
    "stat_cards": "KEY METRICS",
    "bar_chart_slide": "BY THE NUMBERS",
    "line_chart_slide": "TREND",
    "pie_donut_slide": "MIX",
    "waterfall_chart": "BRIDGE",
    "mekko_chart": "MARKET MAP",
    "fishbone_diagram": "ROOT CAUSES",
    "recommendation_card": "RECOMMENDATION",
    "quote_callout": "THE CRUX",
    "pyramid": "FRAMEWORK",
}

_ROLE_KICKERS = {
    "situation": "CONTEXT",
    "complication": "THE CHALLENGE",
    "evidence": "WHAT THE DATA SAYS",
    "resolution": "THE WAY FORWARD",
    "divider": "SECTION",
    "appendix": "APPENDIX",
}


def _kicker_for(data: Dict[str, Any]) -> str:
    explicit = str(data.get("kicker") or "").strip()
    if explicit:
        return explicit.upper()[:60]
    layout = str(data.get("layout") or "")
    role = str(data.get("role_in_arc") or "").strip().lower()
    return _LAYOUT_KICKERS.get(layout) or _ROLE_KICKERS.get(role) or ""


# ── Primitives ────────────────────────────────────────────────────────────


def _text(
    slide, left, top, width, height, text: str, theme: Theme, *,
    size: int, color: str, bold: bool = False, italic: bool = False,
    font: Optional[str] = None, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
    fit: bool = True, min_size: int = 9,
):
    return _r._add_text_box(
        slide, left=left, top=top, width=width, height=height,
        text=str(text or ""), theme=theme, font_name=font or theme.body_font,
        size_pt=size, color_hex=color, bold=bold, italic=italic,
        align=align, anchor=anchor, fit=fit, min_size_pt=min_size,
    )


def _paint_background(slide, hex_color: str) -> None:
    rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, _r.SLIDE_W, _r.SLIDE_H)
    _r._fill_shape(rect, hex_color)
    _r._no_line(rect)
    _no_shadow(rect)
    sp_tree = rect._element.getparent()
    sp_tree.remove(rect._element)
    sp_tree.insert(2, rect._element)


def _no_shadow(shape) -> None:
    try:
        shape.shadow.inherit = False
    except Exception:
        pass


def _rect(slide, left, top, width, height, fill: str, *, rounded: bool = False,
          radius: float = 0.06, border: Optional[str] = None, border_pt: float = 1.0):
    kind = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(kind, left, top, width, height)
    if rounded:
        try:
            shp.adjustments[0] = radius
        except Exception:
            pass
    _r._fill_shape(shp, fill)
    if border:
        shp.line.color.rgb = _r._rgb(border)
        shp.line.width = Pt(border_pt)
    else:
        _r._no_line(shp)
    _no_shadow(shp)
    return shp


def _shape_label(shp, text: str, theme: Theme, *, size: int, color: str = "#FFFFFF",
                 bold: bool = True, font: Optional[str] = None) -> None:
    tf = shp.text_frame
    tf.margin_left = tf.margin_right = Inches(0.02)
    tf.margin_top = tf.margin_bottom = Inches(0.0)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.word_wrap = False
    tf.text = text
    _r._set_para(
        tf.paragraphs[0], font_name=font or theme.title_font, size_pt=size,
        color_hex=color, bold=bold, align=PP_ALIGN.CENTER,
    )


def _badge(slide, left, top, label: str, theme: Theme, *, size=Inches(0.6),
           fill: str = INDIGO, font_pt: int = 22, oval: bool = False) -> None:
    kind = MSO_SHAPE.OVAL if oval else MSO_SHAPE.ROUNDED_RECTANGLE
    shp = slide.shapes.add_shape(kind, left, top, size, size)
    if not oval:
        try:
            shp.adjustments[0] = 0.18
        except Exception:
            pass
    _r._fill_shape(shp, fill)
    _r._no_line(shp)
    _no_shadow(shp)
    _shape_label(shp, label, theme, size=font_pt)


def _pill(slide, right, top, text: str, theme: Theme, *, fill: str = ORANGE) -> None:
    text = str(text or "").strip()[:28]
    if not text:
        return
    width = Inches(min(2.4, 0.35 + 0.085 * len(text)))
    shp = _rect(slide, right - width, top, width, Inches(0.32), fill, rounded=True, radius=0.5)
    _shape_label(shp, text, theme, size=10, font=theme.body_font)


def _accent_bar(slide, left, top, *, width=Inches(0.55), height=Inches(0.12), color: str = ORANGE) -> None:
    _rect(slide, left, top, width, height, color)


def _callout(slide, left, top, width, height, text: str, theme: Theme, *,
             size: int = 14, fill: str = LAVENDER, bar: Optional[str] = ORANGE,
             color: str = INDIGO, bold: bool = True) -> None:
    _rect(slide, left, top, width, height, fill)
    pad = Inches(0.25)
    if bar:
        _rect(slide, left, top, Inches(0.08), height, bar)
    _text(
        slide, left + pad, top, width - pad - Inches(0.2), height, text, theme,
        size=size, color=color, bold=bold, anchor=MSO_ANCHOR.MIDDLE, min_size=10,
    )


def _marker_list(
    slide, items: Sequence[str], theme: Theme, *, left, top, width, height,
    marker: str, size: int = 13, color: str = INK, max_items: int = 6, max_chars: int = 150,
) -> None:
    text_left = left + Inches(0.3)
    text_w = width - Inches(0.3)
    kept, use_pt = _r._clip_bullets_for_box(
        [str(i) for i in items], width=text_w, height=height,
        size_pt=size, max_points=max_items, max_chars=max_chars,
    )
    if not kept:
        return
    cpl = _r._chars_per_line(text_w, use_pt)
    line_h = use_pt * 1.22 / 72.0
    y = top
    bottom = top + height
    for item in kept:
        n_lines = max(1, len(_r._wrap_text_to_lines(item, cpl)))
        h = Inches(n_lines * line_h + 0.1)
        if y + h > bottom:
            break
        _rect(slide, left, y + Inches(0.07), Inches(0.14), Inches(0.14), marker)
        _text(
            slide, text_left, y, text_w, h, item, theme,
            size=use_pt, color=color, fit=False,
        )
        y += h + Inches(0.1)


def _split_heading(text: str) -> Tuple[str, str]:
    """'Heading: detail' → (heading, detail); otherwise ('', text)."""
    s = " ".join(str(text or "").split())
    m = re.match(r"^(.{3,60}?)\s*[:\u2014\u2013-]\s+(.+)$", s)
    if m and len(m.group(1).split()) <= 8:
        body = m.group(2).strip()
        return m.group(1).strip(), body[:1].upper() + body[1:]
    return "", s


# ── Chrome ────────────────────────────────────────────────────────────────


def add_header(slide, title: str, theme: Theme, *, dark: bool = False) -> None:
    kicker = _kicker_for(_slide_ctx.get())
    if kicker:
        _text(
            slide, LEFT, Inches(0.4), Inches(10.5), Inches(0.3), kicker, theme,
            size=11, color=ORANGE, bold=True, anchor=MSO_ANCHOR.MIDDLE, fit=False,
        )
    _text(
        # Stops short of the top-right NSE logo + wordmark.
        slide, LEFT, Inches(0.68), Inches(10.5), Inches(0.82), title, theme,
        size=int(theme.action_title_pt), color="#FFFFFF" if dark else theme.title_color,
        bold=True, font=theme.title_font, anchor=MSO_ANCHOR.MIDDLE, min_size=16,
    )


def add_footer(slide, theme: Theme, deck: DeckState, index: int, *,
               dark: bool = False, note: str = "") -> None:
    color = ON_DARK_MUTED if dark else MUTED
    label = f"NSE  |  {deck.title}" if deck.title else "NSE"
    _text(
        slide, LEFT, FOOTER_Y, Inches(7.6), Inches(0.28), label, theme,
        size=9, color=color, anchor=MSO_ANCHOR.MIDDLE, min_size=8,
    )
    _text(
        slide, Inches(8.4), FOOTER_Y, Inches(3.7), Inches(0.28),
        note or "Confidential \u2014 for Management review", theme,
        size=9, color=color, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE, min_size=8,
    )
    _text(
        slide, Inches(12.2), FOOTER_Y, Inches(0.6), Inches(0.28), str(index), theme,
        size=9, color=color, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE, fit=False,
    )


def add_insight(slide, text: str, theme: Theme, *, top) -> None:
    if not text:
        return
    height = Inches(0.62)
    top = min(top, BODY_BOTTOM - height)
    _callout(slide, LEFT, top, CONTENT_W, height, f"So what: {text}", theme, size=13)


def _dark_canvas(slide, *, band_h=Inches(1.5)) -> None:
    _paint_background(slide, INDIGO_DEEP)
    _rect(slide, 0, 0, _r.SLIDE_W, band_h, INDIGO)


# ── Layout renderers ──────────────────────────────────────────────────────


def render_title_slide(slide, data: Dict[str, Any], theme: Theme, deck: DeckState) -> None:
    _dark_canvas(slide, band_h=Inches(2.2))
    _text(
        slide, LEFT, Inches(0.9), Inches(9.0), Inches(0.4),
        "NATIONAL STOCK EXCHANGE OF INDIA", theme,
        size=13, color=ON_DARK_KICKER, bold=True, anchor=MSO_ANCHOR.MIDDLE, fit=False,
    )
    # NSE logo with the "NSE" wordmark beside it (same mark as every other slide).
    try:
        _r._add_nse_wordmark(slide, Inches(11.35), Inches(0.9), text_hex="#FFFFFF",
                             theme=theme, mark_h=Inches(0.42))
    except Exception:
        pass

    _accent_bar(slide, LEFT, Inches(2.55))
    title = str(data.get("action_title") or deck.title or "Presentation")
    _text(
        slide, LEFT, Inches(2.8), Inches(12.2), Inches(1.05), title, theme,
        size=int(theme.title_slide_title_pt), color="#FFFFFF", bold=True,
        font=theme.title_font, anchor=MSO_ANCHOR.MIDDLE, min_size=26,
    )
    subtitle = str(data.get("subtitle") or deck.subtitle or "")
    if subtitle:
        _text(
            slide, LEFT, Inches(3.9), Inches(12.2), Inches(0.75), subtitle, theme,
            size=int(theme.title_slide_subtitle_pt), color=ORANGE, bold=True,
            font=theme.title_font, anchor=MSO_ANCHOR.MIDDLE, min_size=14,
        )
    description = str(data.get("body_text") or data.get("description") or "")
    if description:
        _text(
            slide, LEFT, Inches(4.75), Inches(11.5), Inches(0.9), description, theme,
            size=15, color="#D7D1EC", anchor=MSO_ANCHOR.TOP, min_size=11,
        )

    audience = str(deck.audience or "").strip()
    if audience:
        _text(
            slide, LEFT, Inches(6.05), Inches(9.0), Inches(0.35),
            f"Prepared for {audience}", theme,
            size=13, color="#FFFFFF", bold=True, anchor=MSO_ANCHOR.MIDDLE, min_size=10,
        )
    stamp = datetime.utcnow().strftime("%B %Y")
    _text(
        slide, LEFT, Inches(6.42), Inches(9.0), Inches(0.35),
        f"National Stock Exchange of India  \u00b7  {stamp}", theme,
        size=12, color=ON_DARK_MUTED, anchor=MSO_ANCHOR.MIDDLE, fit=False,
    )


def render_section_divider(slide, data: Dict[str, Any], theme: Theme) -> None:
    _dark_canvas(slide)
    kicker = _kicker_for(_slide_ctx.get()) or "SECTION"
    _text(
        slide, LEFT, Inches(0.55), Inches(11.0), Inches(0.35), kicker, theme,
        size=12, color=ON_DARK_KICKER, bold=True, anchor=MSO_ANCHOR.MIDDLE, fit=False,
    )
    _accent_bar(slide, LEFT, Inches(2.85))
    _text(
        slide, LEFT, Inches(3.1), Inches(12.2), Inches(1.5),
        str(data.get("action_title") or "Section"), theme,
        size=int(theme.section_divider_title_pt), color="#FFFFFF", bold=True,
        font=theme.title_font, anchor=MSO_ANCHOR.MIDDLE, min_size=24,
    )
    subtitle = str(data.get("subtitle") or "")
    if subtitle:
        _text(
            slide, LEFT, Inches(4.7), Inches(11.5), Inches(0.9), subtitle, theme,
            size=18, color=ON_DARK_LEAD, min_size=12,
        )


def _numbered_cards(slide, cards: List[Dict[str, Any]], theme: Theme, *, top) -> None:
    n = len(cards)
    gap = Inches(0.35)
    width = (CONTENT_W - gap * (n - 1)) / n
    longest = max(len(str(c.get("body") or "")) for c in cards)
    height = min(BODY_BOTTOM - top, Inches(3.9 if longest < 220 else 5.2))
    for i, card in enumerate(cards):
        left = LEFT + i * (width + gap)
        _rect(slide, left, top, width, height, LAVENDER, rounded=True, radius=0.04, border=BORDER)
        pad = Inches(0.3)
        _badge(slide, left + pad, top + pad, str(i + 1), theme)
        _text(
            slide, left + pad, top + Inches(1.1), width - 2 * pad, Inches(0.62),
            str(card.get("headline") or card.get("title") or ""), theme,
            size=16, color=INDIGO, bold=True, font=theme.title_font, min_size=12,
        )
        _text(
            slide, left + pad, top + Inches(1.8), width - 2 * pad, height - Inches(2.0),
            str(card.get("body") or card.get("description") or ""), theme,
            size=13, color=INK, min_size=10,
        )


def _numbered_grid(slide, items: List[Tuple[str, str, str]], theme: Theme, *, top=BODY_TOP) -> None:
    """Up to 6 horizontal cards in a 2-column grid (heading, body, tag)."""
    items = items[:6]
    n = len(items)
    if not n:
        return
    cols = 1 if n <= 2 else 2
    rows = math.ceil(n / cols)
    row_gap = Inches(0.25)
    width = CONTENT_W if cols == 1 else COL_W
    height = (BODY_BOTTOM - top - row_gap * (rows - 1)) / rows
    for i, (heading, body, tag) in enumerate(items):
        r, c = divmod(i, cols)
        left = LEFT + c * (COL_W + COL_GAP)
        y = top + r * (height + row_gap)
        _rect(slide, left, y, width, height, LAVENDER, rounded=True, radius=0.06, border=BORDER)
        badge = Inches(0.42)
        _badge(slide, left + Inches(0.25), y + Inches(0.22), str(i + 1), theme,
               size=badge, fill=ORANGE, font_pt=15, oval=True)
        text_left = left + Inches(0.85)
        text_w = width - Inches(0.85) - Inches(0.25)
        if tag:
            _pill(slide, left + width - Inches(0.2), y + Inches(0.24), tag, theme, fill=INDIGO)
            heading_w = text_w - Inches(1.6)
        else:
            heading_w = text_w
        if heading:
            _text(
                slide, text_left, y + Inches(0.16), heading_w, Inches(0.5), heading, theme,
                size=14, color=INDIGO, bold=True, font=theme.title_font,
                anchor=MSO_ANCHOR.MIDDLE, min_size=11,
            )
            _text(
                slide, text_left, y + Inches(0.66), text_w, height - Inches(0.78), body, theme,
                size=12, color=INK, min_size=9,
            )
        else:
            _text(
                slide, text_left, y + Inches(0.12), text_w, height - Inches(0.24), body, theme,
                size=13, color=INK, anchor=MSO_ANCHOR.MIDDLE, min_size=9,
            )


def _lead_text(data: Dict[str, Any]) -> str:
    for key in ("lead", "subtitle", "insight"):
        val = str(data.get(key) or "").strip()
        if val:
            return val
    return ""


def render_card_slide(slide, data: Dict[str, Any], theme: Theme, *, max_cards: int = 4) -> None:
    _paint_background(slide, PAGE)
    add_header(slide, str(data.get("action_title") or ""), theme)
    cards = [c for c in (data.get("cards") or []) if isinstance(c, dict)]
    lead = _lead_text(data)
    if len(cards) > max_cards:
        top = BODY_TOP
        if lead:
            _callout(slide, LEFT, BODY_TOP, CONTENT_W, Inches(0.8), lead, theme)
            top = BODY_TOP + Inches(1.0)
        _numbered_grid(slide, [
            (str(c.get("headline") or ""), str(c.get("body") or ""), "") for c in cards
        ], theme, top=top)
        return
    while len(cards) < 2:
        cards.append({"headline": "", "body": ""})
    top = BODY_TOP + Inches(0.15)
    if lead:
        _callout(slide, LEFT, BODY_TOP, CONTENT_W, Inches(0.95), lead, theme)
        top = Inches(2.8)
    _numbered_cards(slide, cards, theme, top=top)


def render_title_bullets(slide, data: Dict[str, Any], theme: Theme) -> None:
    _paint_background(slide, PAGE)
    add_header(slide, str(data.get("action_title") or ""), theme)
    bullets = [str(b) for b in (data.get("bullets") or []) if str(b).strip()]
    if not bullets:
        return
    if len(bullets) <= 6:
        _numbered_grid(slide, [(*_split_heading(b), "") for b in bullets], theme)
        return
    _rect(slide, LEFT, BODY_TOP, CONTENT_W, BODY_BOTTOM - BODY_TOP, LAVENDER, rounded=True, radius=0.03)
    _marker_list(
        slide, bullets, theme, left=LEFT + Inches(0.35), top=BODY_TOP + Inches(0.3),
        width=CONTENT_W - Inches(0.7), height=BODY_BOTTOM - BODY_TOP - Inches(0.5),
        marker=INDIGO, size=14, max_items=9,
    )


def render_title_body(slide, data: Dict[str, Any], theme: Theme) -> None:
    _paint_background(slide, PAGE)
    add_header(slide, str(data.get("action_title") or ""), theme)
    body = " ".join(str(data.get("body_text") or "").split())
    if not body:
        return
    parts = re.split(r"(?<=[.!?])\s+", body, maxsplit=1)
    lead, rest = (parts[0], parts[1]) if len(parts) == 2 else (body, "")
    if not rest:
        _callout(slide, LEFT, BODY_TOP, CONTENT_W, Inches(2.4), lead, theme, size=20)
        return
    _callout(slide, LEFT, BODY_TOP, CONTENT_W, Inches(1.0), lead, theme, size=15)
    _rect(slide, LEFT, Inches(2.85), CONTENT_W, BODY_BOTTOM - Inches(2.85),
          LAVENDER, rounded=True, radius=0.03, border=BORDER)
    _text(
        slide, LEFT + Inches(0.35), Inches(3.05), CONTENT_W - Inches(0.7),
        BODY_BOTTOM - Inches(3.25), rest, theme, size=15, color=INK, min_size=11,
    )


def render_two_column(slide, data: Dict[str, Any], theme: Theme) -> None:
    _paint_background(slide, PAGE)
    add_header(slide, str(data.get("action_title") or ""), theme)
    columns = [c if isinstance(c, dict) else {} for c in (data.get("columns") or [])]
    columns = (columns + [{}, {}])[:2]
    top = BODY_TOP
    height = BODY_BOTTOM - top
    band_h = Inches(0.7)
    for i, col in enumerate(columns):
        accent = (TEAL, PURPLE)[i]
        left = LEFT + i * (COL_W + COL_GAP)
        _rect(slide, left, top, COL_W, height, LAVENDER, rounded=True, radius=0.03, border=BORDER)
        _rect(slide, left, top, COL_W, band_h, accent)
        _text(
            slide, left + Inches(0.3), top, COL_W - Inches(2.4), band_h,
            str(col.get("header") or f"Option {i + 1}"), theme,
            size=20, color="#FFFFFF", bold=True, font=theme.title_font,
            anchor=MSO_ANCHOR.MIDDLE, min_size=13,
        )
        tag = str(col.get("tag") or "")
        if tag:
            _pill(slide, left + COL_W - Inches(0.25), top + Inches(0.19), tag, theme)
        takeaway = str(col.get("takeaway") or "")
        list_bottom = top + height - (Inches(1.0) if takeaway else Inches(0.25))
        _marker_list(
            slide, [str(x) for x in (col.get("items") or [])], theme,
            left=left + Inches(0.3), top=top + band_h + Inches(0.3),
            width=COL_W - Inches(0.6), height=list_bottom - (top + band_h + Inches(0.3)),
            marker=accent, size=13,
        )
        if takeaway:
            _callout(
                slide, left + Inches(0.25), top + height - Inches(0.85),
                COL_W - Inches(0.5), Inches(0.65), takeaway, theme, size=12, fill=LAVENDER_2, bar=accent,
            )


def render_four_box(slide, data: Dict[str, Any], theme: Theme, *,
                    labels_override: Optional[Dict[str, str]] = None,
                    accents: Optional[Dict[str, str]] = None) -> None:
    _paint_background(slide, PAGE)
    add_header(slide, str(data.get("action_title") or ""), theme)
    quadrants = data.get("quadrants") or {}
    accents = accents or {"tl": TEAL, "tr": PURPLE, "bl": INDIGO, "br": ORANGE}
    row_gap = Inches(0.25)
    height = (BODY_BOTTOM - BODY_TOP - row_gap) / 2
    band_h = Inches(0.5)
    for idx, key in enumerate(("tl", "tr", "bl", "br")):
        r, c = divmod(idx, 2)
        left = LEFT + c * (COL_W + COL_GAP)
        top = BODY_TOP + r * (height + row_gap)
        q = quadrants.get(key) or {}
        accent = accents[key]
        _rect(slide, left, top, COL_W, height, LAVENDER, rounded=True, radius=0.03, border=BORDER)
        _rect(slide, left, top, COL_W, band_h, accent)
        label = str(q.get("label") or (labels_override or {}).get(key) or key.upper())
        _text(
            slide, left + Inches(0.25), top, COL_W - Inches(0.5), band_h, label, theme,
            size=15, color="#FFFFFF", bold=True, font=theme.title_font,
            anchor=MSO_ANCHOR.MIDDLE, min_size=11,
        )
        _marker_list(
            slide, [str(p) for p in (q.get("points") or [])], theme,
            left=left + Inches(0.25), top=top + band_h + Inches(0.18),
            width=COL_W - Inches(0.5), height=height - band_h - Inches(0.3),
            marker=accent, size=12, max_items=4, max_chars=110,
        )


def render_swot(slide, data: Dict[str, Any], theme: Theme) -> None:
    swot = data.get("swot") or {}
    quadrants = {
        "tl": {"label": "Strengths", "points": swot.get("strengths") or []},
        "tr": {"label": "Weaknesses", "points": swot.get("weaknesses") or []},
        "bl": {"label": "Opportunities", "points": swot.get("opportunities") or []},
        "br": {"label": "Threats", "points": swot.get("threats") or []},
    }
    render_four_box(
        slide, {"action_title": data.get("action_title", ""), "quadrants": quadrants}, theme,
        accents={"tl": TEAL, "tr": ORANGE, "bl": PURPLE, "br": RED},
    )


def render_ansoff(slide, data: Dict[str, Any], theme: Theme) -> None:
    render_four_box(slide, data, theme, labels_override={
        "tl": "Market Penetration",
        "tr": "Product Development",
        "bl": "Market Development",
        "br": "Diversification",
    })


def render_stat_cards(slide, data: Dict[str, Any], theme: Theme) -> None:
    _paint_background(slide, PAGE)
    add_header(slide, str(data.get("action_title") or ""), theme)
    cards = [c for c in (data.get("cards") or []) if isinstance(c, dict)][:5]
    if not cards:
        return
    n = len(cards)
    gap = Inches(0.3)
    width = (CONTENT_W - gap * (n - 1)) / n
    top = BODY_TOP + Inches(0.1)
    height = Inches(3.5)
    glyph = {"up": "\u25B2", "down": "\u25BC"}
    for i, c in enumerate(cards):
        accent = theme.data_palette[i % 3]
        left = LEFT + i * (width + gap)
        _rect(slide, left, top, width, height, LAVENDER, rounded=True, radius=0.04)
        _rect(slide, left, top, width, Inches(0.1), accent)
        pad = Inches(0.25)
        _text(
            slide, left + pad, top + Inches(0.3), width - 2 * pad, Inches(1.1),
            str(c.get("number") or "\u2014"), theme,
            size=int(theme.stat_number_pt), color=accent, bold=True,
            font=theme.title_font, anchor=MSO_ANCHOR.MIDDLE, min_size=20,
        )
        trend = str(c.get("trend") or "").lower()
        label = str(c.get("label") or "")
        if trend in glyph:
            label = f"{glyph[trend]}  {label}"
        _text(
            slide, left + pad, top + Inches(1.5), width - 2 * pad, Inches(0.55), label, theme,
            size=14, color=RED if trend == "down" else INDIGO, bold=True,
            font=theme.title_font, min_size=10,
        )
        _text(
            slide, left + pad, top + Inches(2.1), width - 2 * pad, height - Inches(2.25),
            str(c.get("context") or ""), theme, size=12, color=INK, min_size=9,
        )
    add_insight(slide, str(data.get("insight") or ""), theme, top=top + height + Inches(0.35))


def render_quote_callout(slide, data: Dict[str, Any], theme: Theme) -> None:
    _paint_background(slide, INDIGO_DEEP)
    add_header(slide, str(data.get("action_title") or ""), theme, dark=True)
    q = data.get("quote") or {}
    quote_text = str(q.get("text") or "")
    attribution = str(q.get("attribution") or "")
    body = str(data.get("body_text") or "")

    top = BODY_TOP + Inches(0.2)
    card_h = Inches(2.9)
    _rect(slide, LEFT, top, CONTENT_W, card_h, INDIGO_CARD)
    _rect(slide, LEFT, top, Inches(0.12), card_h, ORANGE)
    _text(
        slide, LEFT + Inches(0.5), top + Inches(0.15), Inches(1.0), Inches(1.0), "\u201C", theme,
        size=72, color=ORANGE, bold=True, font=theme.title_font, fit=False,
    )
    _text(
        slide, LEFT + Inches(1.4), top + Inches(0.35), CONTENT_W - Inches(1.9), Inches(1.75),
        quote_text, theme, size=22, color="#FFFFFF", italic=True, font=theme.title_font,
        anchor=MSO_ANCHOR.MIDDLE, min_size=14,
    )
    if attribution:
        _text(
            slide, LEFT + Inches(1.4), top + Inches(2.2), CONTENT_W - Inches(1.9), Inches(0.45),
            f"\u2014 {attribution}", theme, size=13, color=ORANGE, bold=True, min_size=10,
        )
    if body:
        _text(
            slide, LEFT, top + card_h + Inches(0.35), CONTENT_W, BODY_BOTTOM - (top + card_h + Inches(0.35)),
            body, theme, size=15, color=ON_DARK_LEAD, min_size=11,
        )


def render_recommendation(slide, data: Dict[str, Any], theme: Theme) -> None:
    _paint_background(slide, INDIGO_DEEP)
    add_header(slide, str(data.get("action_title") or ""), theme, dark=True)
    rec = data.get("recommendation") or {}
    headline = str(rec.get("headline") or data.get("action_title") or "Recommendation")
    rationale = str(rec.get("rationale") or "")
    steps = [str(s) for s in (rec.get("next_steps") or []) if str(s).strip()][:4]

    y = BODY_TOP + Inches(0.05)
    if rationale:
        _text(
            slide, LEFT, y, CONTENT_W, Inches(1.0), rationale, theme,
            size=14, color=ON_DARK_LEAD, min_size=10,
        )
        y += Inches(1.15)

    decision_h = Inches(1.2)
    decision_top = BODY_BOTTOM - decision_h
    if steps:
        n = len(steps)
        gap = Inches(0.3)
        width = (CONTENT_W - gap * (n - 1)) / n
        card_h = decision_top - y - Inches(0.3)
        for i, step in enumerate(steps):
            left = LEFT + i * (width + gap)
            accent = CARD_ACCENTS[i % 3]
            _rect(slide, left, y, width, card_h, INDIGO_CARD)
            _rect(slide, left, y, width, Inches(0.1), accent)
            heading, body = _split_heading(step)
            _text(
                slide, left + Inches(0.28), y + Inches(0.25), width - Inches(0.56), Inches(0.55),
                heading or f"Step {i + 1}", theme, size=15, color="#FFFFFF", bold=True,
                font=theme.title_font, min_size=11,
            )
            _text(
                slide, left + Inches(0.28), y + Inches(0.85), width - Inches(0.56),
                card_h - Inches(1.0), body, theme, size=12, color=ON_DARK_BODY, min_size=9,
            )

    _rect(slide, LEFT, decision_top, CONTENT_W, decision_h, ORANGE, rounded=True, radius=0.08)
    _text(
        slide, LEFT + Inches(0.35), decision_top + Inches(0.1), CONTENT_W - Inches(0.7), Inches(0.42),
        "Decision sought", theme, size=15, color="#FFFFFF", bold=True,
        font=theme.title_font, anchor=MSO_ANCHOR.MIDDLE, fit=False,
    )
    _text(
        slide, LEFT + Inches(0.35), decision_top + Inches(0.52), CONTENT_W - Inches(0.7), Inches(0.6),
        headline, theme, size=13, color=DECISION_INK, bold=True, min_size=10,
    )


def render_vertical_insights(slide, data: Dict[str, Any], theme: Theme) -> None:
    """Numbered rows with separate heading and supporting insight columns."""
    _paint_background(slide, PAGE)
    add_header(slide, str(data.get("action_title") or ""), theme)
    cards = [c for c in (data.get("cards") or []) if isinstance(c, dict)][:6]
    lead = _lead_text(data)
    top = BODY_TOP + Inches(0.15)
    if lead:
        _callout(slide, LEFT, BODY_TOP, CONTENT_W, Inches(0.8), lead, theme)
        top = BODY_TOP + Inches(1.0)
    if not cards:
        return
    gap = Inches(0.16)
    row_height = (BODY_BOTTOM - top - gap * (len(cards) - 1)) / len(cards)
    for i, card in enumerate(cards):
        y = top + i * (row_height + gap)
        _rect(slide, LEFT, y, CONTENT_W, row_height, LAVENDER, rounded=True, border=BORDER)
        _rect(slide, LEFT, y, Inches(0.06), row_height, INDIGO)
        _text(
            slide, LEFT + Inches(0.28), y + Inches(0.12), Inches(0.45),
            row_height - Inches(0.24), f"{i + 1:02d}", theme,
            size=18, color=INDIGO, bold=True, min_size=11,
        )
        _text(
            slide, LEFT + Inches(0.88), y + Inches(0.10), Inches(3.0),
            row_height - Inches(0.20), str(card.get("headline") or card.get("title") or ""),
            theme, size=15, color=INDIGO, bold=True, min_size=11,
        )
        _text(
            slide, LEFT + Inches(4.15), y + Inches(0.10), CONTENT_W - Inches(4.45),
            row_height - Inches(0.20), str(card.get("body") or card.get("description") or ""),
            theme, size=12, color=INK, min_size=10,
        )


def render_executive_summary_variant(slide, data, theme, deck):
    if data.get("layout_variant") == "vertical_insights":
        return render_vertical_insights(slide, data, theme)
    return render_card_slide(slide, data, theme)


def render_three_column_variant(slide, data, theme, deck):
    if data.get("layout_variant") == "stacked_insights":
        return render_vertical_insights(slide, data, theme)
    return render_card_slide(slide, data, theme, max_cards=3)


RENDERERS = {
    "title_slide": render_title_slide,
    "section_divider": lambda s, d, t, deck: render_section_divider(s, d, t),
    "executive_summary": render_executive_summary_variant,
    "three_column_cards": render_three_column_variant,
    "title_bullets": lambda s, d, t, deck: render_title_bullets(s, d, t),
    "image_left_text_right": lambda s, d, t, deck: _r._render_image_left_text_right(s, d, t),
    "title_body": lambda s, d, t, deck: render_title_body(s, d, t),
    "two_column": lambda s, d, t, deck: render_two_column(s, d, t),
    "four_box_matrix": lambda s, d, t, deck: render_four_box(s, d, t),
    "swot_matrix": lambda s, d, t, deck: render_swot(s, d, t),
    "ansoff_matrix": lambda s, d, t, deck: render_ansoff(s, d, t),
    "stat_cards": lambda s, d, t, deck: render_stat_cards(s, d, t),
    "quote_callout": lambda s, d, t, deck: render_quote_callout(s, d, t),
    "recommendation_card": lambda s, d, t, deck: render_recommendation(s, d, t),
}
