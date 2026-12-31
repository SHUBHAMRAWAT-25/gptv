"""Cards with a coloured header, sized to their content (two-column, comparison, four-box, SWOT).

Text is measured first. Every card on the slide is as tall as the longest one needs (with
a minimum, so short content does not leave the slide blank). Text is centred vertically in
its card. The title moves with the cards, so the gap between them is always the same and
the two together sit in the middle of the slide.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.util import Inches, Pt

from .render_helpers import (
    _add_text_box, _clip_bullets_for_box, _fill_shape, _no_line, _rgb, _set_para,
)
from .text_measure import TextStyle, resolve_font, text_height
from .themes import Theme

_PAD = 0.28            # space between the card edge and its text
_ITEM_GAP = 0.14
_MARKER = 0.13
_TEXT_INDENT = 0.30    # marker column
_RADIUS = 0.14
_LINE = 1.18
_MAX_PT, _MIN_PT = 18, 9
_MIN_FILL = 0.65       # cards use at least this share of the height available to them


def _style(theme: Theme, size: int, bold: bool = False) -> TextStyle:
    return TextStyle(theme.body_font, size, bold, _LINE)


def _item_height(text: str, width: float, theme: Theme, size: int) -> float:
    # The lead-in before ": " is bold and slightly wider, so measure a little narrow.
    return text_height(text, width * (0.95 if ": " in text else 1.0), _style(theme, size))


def _measure(card: Dict[str, Any], width: float, theme: Theme, size: int, band: float) -> float:
    inner = width - 2 * _PAD
    heights = [_item_height(t, inner - _TEXT_INDENT, theme, size) for t in card["items"]]
    total = band + 2 * _PAD + sum(heights) + _ITEM_GAP * max(0, len(heights) - 1)
    if card.get("takeaway"):
        total += _takeaway_height(card["takeaway"], inner, theme, size) + (_PAD if heights else 0)
    return total


def _takeaway_height(text: str, inner: float, theme: Theme, size: int) -> float:
    return text_height(text, inner - 0.36, _style(theme, size, True)) + 0.22


def _write(slide, x: float, y: float, w: float, h: float, text: str, theme: Theme, size: int,
           *, bold: bool = False, color: Optional[str] = None, anchor=MSO_ANCHOR.TOP) -> None:
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = anchor
    p = tf.paragraphs[0]
    p.line_spacing = Pt(size * _LINE)
    family, _ = resolve_font(theme.body_font, bold)
    lead, sep, rest = text.partition(": ")
    if sep and not bold and len(lead.split()) <= 8:
        p.add_run().text = lead + ": "
        p.add_run().text = rest
        _set_para(p, font_name=family, size_pt=size, color_hex=color or theme.body_color)
        p.runs[0].font.bold = True
        p.runs[0].font.color.rgb = _rgb(theme.title_color)
    else:
        p.text = text
        _set_para(p, font_name=family, size_pt=size, color_hex=color or theme.body_color, bold=bold)


def _shape(slide, kind, x: float, y: float, w: float, h: float, fill: str):
    shape = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    _fill_shape(shape, fill)
    _no_line(shape)
    shape.shadow.inherit = False
    return shape


def draw_header_cards(
    slide, cards: List[Dict[str, Any]], theme: Theme, *,
    left: float, top: float, width: float, bottom: float, gap: float = 0.36,
    cols: int = 2, max_items: int = 6, band: float = 0.6, header_pt: int = 18,
    takeaway_fill: Optional[str] = None,
) -> None:
    """Draw ``cards`` in a grid. All measurements are in inches.

    Card keys: header, items, accent; optional fill, tag and takeaway.
    """
    cards = [{**c, "takeaway": str(c.get("takeaway") or "").strip(),
              "items": [t for t in (" ".join(str(i or "").split()) for i in c.get("items") or []) if t][:max_items]}
             for c in cards]
    if not cards:
        return
    row_gap = min(gap, 0.25)
    card_w = (width - gap * (cols - 1)) / cols
    n_rows = -(-len(cards) // cols)
    room = bottom - top

    each_room = (room - row_gap * (n_rows - 1)) / n_rows
    for size in range(_MAX_PT, _MIN_PT - 1, -1):
        height = max(_measure(c, card_w, theme, size, band) for c in cards)
        if height <= each_room:
            # Short text: keep the cards tall enough that the slide does not look blank.
            height = max(height, each_room * _MIN_FILL)
            break
    else:
        # Too much text even at the smallest size: shorten the bullets to fit equal rows.
        size, height = _MIN_PT, each_room
        inner = card_w - 2 * _PAD
        for c in cards:
            space = each_room - band - 2 * _PAD
            if c["takeaway"]:
                space -= _takeaway_height(c["takeaway"], inner, theme, size) + _PAD
            while c["items"] and _measure(c, card_w, theme, size, band) > each_room:
                shorter, _ = _clip_bullets_for_box(
                    c["items"], width=Inches(inner - _TEXT_INDENT), height=Inches(max(0.3, space)),
                    size_pt=size, max_points=len(c["items"]), max_chars=110)
                c["items"] = shorter if shorter != c["items"] else c["items"][:-1]

    used = n_rows * height + (n_rows - 1) * row_gap
    shift = max(0.0, room - used) / 2
    _move_title_block(slide, shift)
    first = top + shift
    for i, card in enumerate(cards):
        row, col = divmod(i, cols)
        _draw_card(slide, card, theme, left + col * (card_w + gap), first + row * (height + row_gap),
                   card_w, height, size, band, header_pt, takeaway_fill or theme.bg_color)


def _move_title_block(slide, inches: float) -> None:
    """Move what is already drawn above the cards (title, kicker, accent bar, banner).

    The background, the logo in the top-right corner and the footer strip stay in place.
    """
    for shape in slide.shapes:
        if shape.left < Inches(2) and shape.top < Inches(2.3) and shape.height < Inches(2):
            shape.top = shape.top + Inches(inches)


def _draw_card(slide, card: Dict[str, Any], theme: Theme, x: float, y: float, w: float, h: float,
               size: int, band: float, header_pt: int, takeaway_fill: str) -> None:
    accent = card["accent"]
    box = _shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h, card.get("fill") or theme.card_color)
    box.adjustments[0] = _RADIUS / min(w, h)
    box.line.color.rgb = _rgb(theme.card_border)
    box.line.width = Pt(1)
    # Rounded only at the top, so the header follows the card's corners.
    head = _shape(slide, MSO_SHAPE.ROUND_2_SAME_RECTANGLE, x, y, w, band, accent)
    head.adjustments[0], head.adjustments[1] = _RADIUS / min(w, band), 0

    tag = str(card.get("tag") or "").strip()[:28]
    tag_w = min(2.4, 0.35 + 0.085 * len(tag)) if tag else 0
    _add_text_box(
        slide, left=Inches(x + _PAD - 0.05), top=Inches(y + 0.03),
        width=Inches(w - 2 * _PAD + 0.1 - (tag_w + 0.1 if tag else 0)), height=Inches(band - 0.06),
        text=str(card.get("header") or ""), theme=theme, font_name=theme.title_font, size_pt=header_pt,
        color_hex=card.get("header_color") or "#FFFFFF", bold=True, anchor=MSO_ANCHOR.MIDDLE,
        fit=True, min_size_pt=11,
    )
    if tag:
        pill = _shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x + w - 0.2 - tag_w, y + (band - 0.32) / 2,
                      tag_w, 0.32, theme.card_color)
        pill.adjustments[0] = 0.5
        tf = pill.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.word_wrap = False
        tf.text = tag
        _set_para(tf.paragraphs[0], font_name=theme.body_font, size_pt=10, color_hex=theme.title_color, bold=True)

    inner = w - 2 * _PAD
    heights = [_item_height(t, inner - _TEXT_INDENT, theme, size) for t in card["items"]]
    block = sum(heights) + _ITEM_GAP * max(0, len(heights) - 1)
    space = h - band - 2 * _PAD
    if card["takeaway"]:
        space -= _takeaway_height(card["takeaway"], inner, theme, size) + _PAD
    cursor = y + band + _PAD + max(0.0, space - block) / 2
    for text, item_h in zip(card["items"], heights):
        _shape(slide, MSO_SHAPE.RECTANGLE, x + _PAD, cursor + (size * _LINE / 72 - _MARKER) / 2,
               _MARKER, _MARKER, accent)
        _write(slide, x + _PAD + _TEXT_INDENT, cursor, inner - _TEXT_INDENT, item_h, text, theme, size)
        cursor += item_h + _ITEM_GAP

    if card["takeaway"]:
        note_h = _takeaway_height(card["takeaway"], inner, theme, size)
        note_y = y + h - _PAD - note_h
        note = _shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x + _PAD, note_y, inner, note_h, takeaway_fill)
        note.adjustments[0] = 0.08 / min(inner, note_h)
        _write(slide, x + _PAD + 0.18, note_y + 0.11, inner - 0.36, note_h - 0.22, card["takeaway"],
               theme, size, bold=True, color=theme.title_color)
