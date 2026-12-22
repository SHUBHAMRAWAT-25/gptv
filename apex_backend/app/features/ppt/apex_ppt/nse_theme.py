"""
NSE Theme definitions: colors, fonts, spacing for NSE presentation design.

This module defines the NSE-specific theme based on the NSE_AIML_Policy_SCOT_Approval_6862.pptx
presentation design elements.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Tuple


@dataclass(frozen=True)
class Theme:
    name: str
    label: str                       # human-readable label

    # Core palette ---------------------------------------------------
    bg_color: str                    # slide background
    title_color: str                 # main title / action title
    subtitle_color: str
    body_color: str                  # bullets / paragraphs
    accent_color: str                # chart highlights, accent bar
    secondary_accent: str
    muted_color: str                 # footnotes, low-emphasis text

    # Chart / data palette (6 colors used in rotation)
    data_palette: Tuple[str, ...] = (
        "#1F4E79", "#2E75B6", "#9DC3E6", "#BDD7EE", "#DEEBF7", "#F2F2F2",
    )

    # Typography -----------------------------------------------------
    title_font: str = "Calibri"
    body_font: str = "Calibri"
    mono_font: str = "Consolas"      # used in code / stats cards

    title_slide_title_pt: int = 44
    title_slide_subtitle_pt: int = 22
    section_divider_title_pt: int = 40
    action_title_pt: int = 28
    subtitle_pt: int = 16
    body_pt: int = 14
    bullet_pt: int = 14
    caption_pt: int = 10
    table_header_pt: int = 12
    table_body_pt: int = 11
    stat_number_pt: int = 44

    # Style toggles --------------------------------------------------
    title_bold: bool = True
    dark_mode: bool = False          # if True, tweaks for dark backgrounds
    use_accent_bar: bool = True      # colored strip left of title


# ── NSE Theme Definitions ─────────────────────────────────────────────────────

# NSE Blue Theme - Based on NSE_AIML_Policy_SCOT_Approval_6862.pptx
# Uses NSE's signature blue color scheme with professional consulting styling
_NSE_BLUE = Theme(
    name="nse_blue",
    label="NSE Blue",
    bg_color="#FFFFFF",
    title_color="#003366",           # NSE deep blue (similar to NSE logo)
    subtitle_color="#0066CC",        # NSE bright blue accent
    body_color="#333333",
    accent_color="#0066CC",          # NSE blue accent
    secondary_accent="#0099CC",      # Lighter NSE blue
    muted_color="#666666",
    data_palette=(
        "#003366", "#0066CC", "#0099CC", "#3399FF", "#66CCFF", "#CCDDFF",
    ),
    title_font="Calibri",            # Clean sans-serif for modern look
    body_font="Calibri",
    title_bold=True,
)

# NSE Dark Blue Theme - For more contrast
_NSE_DARK_BLUE = Theme(
    name="nse_dark_blue",
    label="NSE Dark Blue",
    bg_color="#FFFFFF",
    title_color="#002244",           # Very deep NSE blue
    subtitle_color="#0055AA",        # Medium NSE blue
    body_color="#333333",
    accent_color="#0055AA",
    secondary_accent="#0077CC",
    muted_color="#555555",
    data_palette=(
        "#002244", "#0055AA", "#0077CC", "#0099EE", "#33BBFF", "#66CCFF",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
)

# NSE Professional Theme - Corporate neutral with NSE branding
_NSE_PROFESSIONAL = Theme(
    name="nse_professional",
    label="NSE Professional",
    bg_color="#FFFFFF",
    title_color="#1A1A2E",           # Dark navy
    subtitle_color="#16213E",        # Deep blue
    body_color="#333333",
    accent_color="#E94560",          # NSE red accent
    secondary_accent="#0F3460",      # Dark blue
    muted_color="#666666",
    data_palette=(
        "#1A1A2E", "#16213E", "#E94560", "#0F3460", "#533483", "#E6E6E6",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
)


# ── Theme Registry ────────────────────────────────────────────────────────────

_THEMES: Dict[str, Theme] = {
    t.name: t for t in (
        _NSE_BLUE, _NSE_DARK_BLUE, _NSE_PROFESSIONAL,
    )
}

DEFAULT_THEME = "nse_blue"


def get_theme(name: str) -> Theme:
    """Resolve theme name -> Theme. Unknown names fall back to default."""
    if not name:
        return _THEMES[DEFAULT_THEME]
    key = name.strip().lower().replace("-", "_").replace(" ", "_")
    return _THEMES.get(key, _THEMES[DEFAULT_THEME])


def all_theme_names() -> Tuple[str, ...]:
    return tuple(_THEMES.keys())


def theme_label(name: str) -> str:
    return get_theme(name).label


# ── Color Helpers ─────────────────────────────────────────────────────────────


def hex_to_rgb_tuple(value: str) -> Tuple[int, int, int]:
    """Hex string '#RRGGBB' -> (r, g, b). Tolerant of missing '#'."""
    h = (value or "#000000").lstrip("#").strip()
    if len(h) != 6:
        return (0x33, 0x33, 0x33)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (0x33, 0x33, 0x33)