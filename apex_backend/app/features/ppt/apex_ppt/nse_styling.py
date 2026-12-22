"""
NSE Styling module for PPT generation.

This module provides styling helpers to apply NSE-specific design elements
to presentations based on NSE_AIML_Policy_SCOT_Approval_6862.pptx.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from . import renderer
from .state import DeckState
from .themes import get_theme, Theme


def apply_nse_styling(deck: DeckState, theme_name: Optional[str] = None) -> DeckState:
    """Apply NSE styling to a deck.
    
    Args:
        deck: The deck to style
        theme_name: Optional theme name (nse_blue, nse_dark_blue, nse_professional)
                   If None, uses the deck's theme or defaults to nse_blue
    
    Returns:
        The styled deck
    """
    if theme_name is None:
        theme_name = deck.theme if deck.theme else "nse_blue"
    
    theme = get_theme(theme_name)
    
    # Create a new deck with the NSE theme
    styled_deck = DeckState(
        title=deck.title,
        subtitle=deck.subtitle,
        theme=theme.name,
        narrative_arc=deck.narrative_arc,
        situation=deck.situation,
        complication=deck.complication,
        resolution=deck.resolution,
        audience=deck.audience,
        tone=deck.tone,
        depth=deck.depth,
        purpose=deck.purpose,
        slides=deck.slides,
        version=deck.version,
        last_action=f"applied NSE styling with theme: {theme.name}",
    )
    
    return styled_deck


def get_nse_theme_colors(theme_name: str = "nse_blue") -> Dict[str, str]:
    """Get the color palette for an NSE theme.
    
    Args:
        theme_name: The theme name (nse_blue, nse_dark_blue, nse_professional)
    
    Returns:
        Dictionary of color names to hex values
    """
    theme = get_theme(theme_name)
    return {
        "bg_color": theme.bg_color,
        "title_color": theme.title_color,
        "subtitle_color": theme.subtitle_color,
        "body_color": theme.body_color,
        "accent_color": theme.accent_color,
        "secondary_accent": theme.secondary_accent,
        "muted_color": theme.muted_color,
    }


def get_nse_theme_fonts(theme_name: str = "nse_blue") -> Dict[str, str]:
    """Get the font configuration for an NSE theme.
    
    Args:
        theme_name: The theme name (nse_blue, nse_dark_blue, nse_professional)
    
    Returns:
        Dictionary of font names to font family strings
    """
    theme = get_theme(theme_name)
    return {
        "title_font": theme.title_font,
        "body_font": theme.body_font,
        "mono_font": theme.mono_font,
    }


def get_nse_theme_sizes(theme_name: str = "nse_blue") -> Dict[str, int]:
    """Get the font size configuration for an NSE theme.
    
    Args:
        theme_name: The theme name (nse_blue, nse_dark_blue, nse_professional)
    
    Returns:
        Dictionary of size names to point sizes
    """
    theme = get_theme(theme_name)
    return {
        "title_slide_title_pt": theme.title_slide_title_pt,
        "title_slide_subtitle_pt": theme.title_slide_subtitle_pt,
        "section_divider_title_pt": theme.section_divider_title_pt,
        "action_title_pt": theme.action_title_pt,
        "subtitle_pt": theme.subtitle_pt,
        "body_pt": theme.body_pt,
        "bullet_pt": theme.bullet_pt,
        "caption_pt": theme.caption_pt,
        "table_header_pt": theme.table_header_pt,
        "table_body_pt": theme.table_body_pt,
        "stat_number_pt": theme.stat_number_pt,
    }