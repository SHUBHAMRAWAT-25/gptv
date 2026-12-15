"""Custom layouts for NSE presentations."""

from __future__ import annotations

from typing import Any, Dict

from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

from .themes import Theme
from .renderer import (
    _set_background, _add_title_bar, _fill_shape, _no_line, _add_text_box,
    _rgb, SLIDE_W, SLIDE_H, MARGIN_X, CONTENT_TOP, CONTENT_BOTTOM
)

def _render_objectives_cards(slide, data: Dict[str, Any], theme: Theme) -> None:
    """
    Render objectives cards layout matching the NSE design in the second image.

    This creates a 2x3 grid of cards with icons, similar to the "Six objectives of the AIML-AMP" slide.
    """
    _set_background(slide, "#FFFFFF")  # White background as requested

    # Add title bar with blue background (custom for this layout)
    # Create blue header section
    header_height = Inches(1.2)
    header_box = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        MARGIN_X,
        CONTENT_TOP - Inches(0.2),
        SLIDE_W - 2 * MARGIN_X,
        header_height
    )
    _fill_shape(header_box, "#4A90E2")  # Blue header background
    _no_line(header_box)

    # Add "OBJECTIVES" text in orange
    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.2),
        top=CONTENT_TOP - Inches(0.2),
        width=Inches(2.0),
        height=header_height,
        text="OBJECTIVES",
        theme=theme,
        font_name=theme.title_font,
        size_pt=18,
        color_hex="#FF6B35",  # Orange color
        bold=True,
        anchor=MSO_ANCHOR.MIDDLE,
    )

    # Add main title below the header
    title_text = str(data.get("action_title", "Objectives"))
    _add_text_box(
        slide,
        left=MARGIN_X + Inches(2.5),
        top=CONTENT_TOP - Inches(0.2),
        width=SLIDE_W - 2 * MARGIN_X - Inches(2.7),
        height=header_height,
        text=title_text,
        theme=theme,
        font_name=theme.title_font,
        size_pt=24,
        color_hex="#FFFFFF",  # White text
        bold=True,
        anchor=MSO_ANCHOR.MIDDLE,
    )

    # Add subtitle if present
    subtitle = str(data.get("subtitle") or "")
    if subtitle:
        _add_text_box(
            slide,
            left=MARGIN_X,
            top=CONTENT_TOP + Inches(0.1),
            width=SLIDE_W - 2 * MARGIN_X,
            height=Inches(0.5),
            text=subtitle,
            theme=theme,
            size_pt=theme.body_pt,
            color_hex=theme.body_color,
        )

    # Calculate card layout (2 rows, 3 columns)
    cards = data.get("cards") or []
    # Ensure we have exactly 6 cards
    while len(cards) < 6:
        cards.append({"icon": "", "headline": "", "body": ""})

    # Card dimensions - increased height for better text spacing
    card_width = (SLIDE_W - 2 * MARGIN_X - Inches(0.4)) / 3
    card_height = (CONTENT_BOTTOM - (CONTENT_TOP + Inches(0.8)) - Inches(0.4)) / 2 + Inches(0.5)
    card_gap_x = Inches(0.2)
    card_gap_y = Inches(0.2)

    # Render cards in 2x3 grid
    for row in range(2):
        for col in range(3):
            card_idx = row * 3 + col
            if card_idx >= len(cards):
                continue

            card = cards[card_idx]
            card_left = MARGIN_X + col * (card_width + card_gap_x)
            card_top = CONTENT_TOP + Inches(0.8) + row * (card_height + card_gap_y)

            # Card background (light blue)
            card_box = slide.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE,
                card_left,
                card_top,
                card_width,
                card_height
            )
            _fill_shape(card_box, "#E6F2FF")  # Light blue background
            card_box.line.color.rgb = _rgb("#4A90E2")  # Blue border
            card_box.line.width = Pt(2)

            # Icon circle
            icon = slide.shapes.add_shape(
                MSO_SHAPE.OVAL,
                card_left + Inches(0.2),
                card_top + Inches(0.2),
                Inches(0.6),
                Inches(0.6),
            )
            # Use accent color for icon background
            _fill_shape(icon, theme.accent_color)
            _no_line(icon)

            # Headline - slightly reduced height to give more space to body
            _add_text_box(
                slide,
                left=card_left + Inches(1.0),
                top=card_top + Inches(0.2),
                width=card_width - Inches(1.2),
                height=Inches(0.7),
                text=str(card.get("headline") or f"Objective {card_idx + 1}"),
                theme=theme,
                font_name=theme.title_font,
                size_pt=14,
                color_hex="#1A1A2E",  # Dark text
                bold=True,
            )

            # Body text - increased height for 6-7 lines
            _add_text_box(
                slide,
                left=card_left + Inches(0.2),
                top=card_top + Inches(0.9),
                width=card_width - Inches(0.4),
                height=card_height - Inches(1.1),
                text=str(card.get("body") or ""),
                theme=theme,
                size_pt=theme.body_pt - 2,
                color_hex=theme.body_color,
            )

    # Add colored bar at the bottom (blue, red, yellow)
    bottom_bar_height = Inches(0.3)
    bottom_bar_top = SLIDE_H - bottom_bar_height - Inches(0.1)

    # Blue section
    blue_section = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        MARGIN_X,
        bottom_bar_top,
        (SLIDE_W - 2 * MARGIN_X) / 3,
        bottom_bar_height
    )
    _fill_shape(blue_section, "#4A90E2")
    _no_line(blue_section)

    # Red section
    red_section = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        MARGIN_X + (SLIDE_W - 2 * MARGIN_X) / 3,
        bottom_bar_top,
        (SLIDE_W - 2 * MARGIN_X) / 3,
        bottom_bar_height
    )
    _fill_shape(red_section, "#E94560")  # Red color
    _no_line(red_section)

    # Yellow section
    yellow_section = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        MARGIN_X + 2 * (SLIDE_W - 2 * MARGIN_X) / 3,
        bottom_bar_top,
        (SLIDE_W - 2 * MARGIN_X) / 3,
        bottom_bar_height
    )
    _fill_shape(yellow_section, "#F5A623")  # Yellow color
    _no_line(yellow_section)

# Add the new layout to the renderer's RENDERERS dictionary
# This should be done in renderer.py, but we'll document it here
"""
To use this layout, add to renderer.py:

RENDERERS = {
    ...
    "objectives_cards": lambda s, d, t, deck: _render_objectives_cards(s, d, t),
    ...
}
"""