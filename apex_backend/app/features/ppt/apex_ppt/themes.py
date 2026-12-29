"""
Theme definitions: colors, fonts, spacing for each supported design.

A Theme is a pure data object — the renderer reads it and applies values
directly to shapes. We keep everything in hex + point sizes so it's easy
to preview, diff, and edit by hand.

Users choose from the visually distinct themes in ``SELECTABLE_THEMES``. The rest
look too similar to one of those; they stay registered so saved decks still render,
and ``canonical_theme`` maps them to their replacement for new decks.

Sizing (16:9 slide, 13.333 x 7.5 inches = 12192000 x 6858000 EMU):
    title_bar   : top 0.9"         title text baseline
    body        : 0.4" margins, 1.4" top gutter
    accent_bar  : small colored strip left of titles
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class TypographySpec:
    title_font: str
    body_font: str
    mono_font: str
    action_title_pt: int
    subtitle_pt: int
    body_pt: int
    bullet_pt: int
    caption_pt: int
    minimum_body_size_pt: int = 14

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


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

    # Boxes and cover ------------------------------------------------
    card_color: str = "#F8FAFC"      # fill of the rounded content boxes
    card_border: str = "#CBD5E1"
    cover_color: str = ""            # cover + closing background; "" = title_color (bg_color on dark themes)
    accent_text_color: str = ""      # small accent-coloured text; "" = accent_color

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
    # "classic" = generic renderers + NSE strip/wordmark chrome;
    # "indigo"  = reference design system in ``indigo_design.py``.
    design: str = "classic"

    # Wizard metadata ------------------------------------------------
    description: str = ""
    category: str = "general"        # "nse" | "consulting" | "general" | "dark"
    best_for: str = ""

    @property
    def cover(self) -> str:
        """Background of the cover and closing slides."""
        return self.cover_color or (self.bg_color if self.dark_mode else self.title_color)

    @property
    def accent_text(self) -> str:
        """Accent colour for text, dark enough to read on ``card_color``."""
        return self.accent_text_color or self.accent_color

    def get_typography_spec(self) -> TypographySpec:
        """Return the stable typography spec for this theme."""
        return TypographySpec(
            title_font=self.title_font,
            body_font=self.body_font,
            mono_font=self.mono_font,
            action_title_pt=self.action_title_pt,
            subtitle_pt=self.subtitle_pt,
            body_pt=self.body_pt,
            bullet_pt=self.bullet_pt,
            caption_pt=self.caption_pt,
            minimum_body_size_pt=14,
        )


# ── Theme registry ─────────────────────────────────────────────────────────

_MCKINSEY_BLUE = Theme(
    description="Consulting style, serif titles",
    category="consulting",
    best_for="Executive presentations",
    name="mckinsey_blue",
    label="McKinsey Blue",
    bg_color="#FFFFFF",
    title_color="#051C2C",           # deep navy, McKinsey's signature
    subtitle_color="#2251FF",        # McKinsey bright blue accent
    body_color="#333333",
    accent_color="#2251FF",
    secondary_accent="#00A9F4",
    muted_color="#6F6F6F",
    data_palette=(
        "#051C2C", "#2251FF", "#00A9F4", "#8FBCE6", "#B3B3B3", "#E6E6E6",
    ),
    title_font="Georgia",            # serif title = consulting tier
    body_font="Calibri",
    title_bold=True,
)

_BCG_GREEN = Theme(
    description="Green cover, soft green slides",
    category="nse",
    best_for="Strategy and sustainability",
    name="bcg_green",
    label="NSE Green",
    bg_color="#EFF8F2",
    title_color="#004B3B",           # BCG forest
    subtitle_color="#00803A",
    body_color="#2B2B2B",
    accent_color="#00803A",
    secondary_accent="#C2A33F",      # BCG gold
    muted_color="#6B7280",
    card_color="#CBE8D5",
    card_border="#98CFAC",
    accent_text_color="#006B30",
    data_palette=(
        "#004B3B", "#C2A33F", "#00803A", "#77B800", "#8A9A92", "#CBE8D5",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
)

_BAIN_RED = Theme(
    description="Charcoal cover, soft red slides",
    category="nse",
    best_for="High-impact proposals",
    name="bain_red",
    label="NSE Red",
    bg_color="#FCF3F3",
    title_color="#2B2B2B",
    subtitle_color="#C8102E",        # Bain red
    body_color="#333333",
    accent_color="#C8102E",
    secondary_accent="#4A5A6A",      # slate
    muted_color="#6B7280",
    card_color="#F6D5D8",
    card_border="#E6A9AF",
    accent_text_color="#A50D26",
    data_palette=(
        "#C8102E", "#4A5A6A", "#2B2B2B", "#8C9CA8", "#E08A95", "#F6D5D8",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
)

_CORPORATE_NEUTRAL = Theme(
    description="Safe for any audience",
    category="general",
    best_for="General business reviews",
    name="corporate_neutral",
    label="Corporate Neutral",
    bg_color="#FFFFFF",
    title_color="#1F3A5F",
    subtitle_color="#3A6EA5",
    body_color="#333333",
    accent_color="#3A6EA5",
    secondary_accent="#F2994A",
    muted_color="#6F6F6F",
    data_palette=(
        "#1F3A5F", "#3A6EA5", "#73A6D6", "#A9CCE3", "#F2994A", "#F2F2F2",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
)

_LIGHT_NEUTRAL = Theme(
    description="Slate cover, teal accents",
    category="nse",
    best_for="Handouts and reading decks",
    name="light_neutral",
    label="NSE Grey",
    bg_color="#F3F5F7",
    title_color="#1F2937",
    subtitle_color="#0F766E",
    body_color="#374151",
    accent_color="#0F766E",
    secondary_accent="#64748B",
    muted_color="#6B7280",
    card_color="#DCE2E9",
    card_border="#B9C4D0",
    data_palette=(
        "#0F766E", "#64748B", "#1F2937", "#94A3B8", "#5EADA5", "#DCE2E9",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
)

_DARK_NEUTRAL = Theme(
    description="Dark slides, sky-blue accents",
    category="nse",
    best_for="Presenting on screen",
    name="dark_neutral",
    label="NSE Dark",
    bg_color="#111827",
    title_color="#F9FAFB",
    subtitle_color="#38BDF8",
    body_color="#E5E7EB",
    accent_color="#38BDF8",
    secondary_accent="#64748B",
    muted_color="#9CA3AF",
    card_color="#1F2937",
    card_border="#374151",
    data_palette=(
        "#38BDF8", "#F59E0B", "#A3E635", "#A78BFA", "#64748B", "#CBD5E1",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
    dark_mode=True,
)

_STARTUP_DARK = Theme(
    description="Dark background, bright accents",
    category="dark",
    best_for="Product and tech showcases",
    name="startup_dark",
    label="Startup Dark",
    bg_color="#0F1117",              # near-black
    title_color="#FFFFFF",
    subtitle_color="#7DF9FF",        # cyan
    body_color="#E4E6EB",
    accent_color="#7DF9FF",
    secondary_accent="#FF5E78",      # neon pink
    muted_color="#9CA3AF",
    card_color="#1B1E26",
    card_border="#334155",
    data_palette=(
        "#7DF9FF", "#FF5E78", "#FFD166", "#06D6A0", "#9B5DE5", "#F1F1F1",
    ),
    title_font="Segoe UI",
    body_font="Segoe UI",
    title_bold=True,
    dark_mode=True,
    use_accent_bar=False,
)


# ── NSE Theme Definitions ─────────────────────────────────────────────────────

# NSE Blue Theme - Based on NSE_AIML_Policy_SCOT_Approval_6862.pptx
# Uses NSE's signature blue color scheme with professional consulting styling
_NSE_BLUE = Theme(
    description="Navy cover, clean blue accents",
    category="nse",
    best_for="Circulars and formal reports",
    name="nse_blue",
    label="NSE Blue",
    bg_color="#EFF5FC",
    title_color="#003366",  
    #title_color="#FFFFFF",         # NSE deep blue (similar to NSE logo)
    subtitle_color="#0066CC",        # NSE bright blue accent
    body_color="#333333",
    accent_color="#0066CC",          # NSE blue accent
    secondary_accent="#0099CC",      # Lighter NSE blue
    muted_color="#666666",
    card_color="#CCE0F5",
    card_border="#9DC3EA",
    accent_text_color="#0052A3",
    data_palette=(
        "#003366", "#0066CC", "#0099CC", "#3399FF", "#66CCFF", "#CCDDFF",
    ),
    title_font="Calibri",            # Clean sans-serif for modern look
    body_font="Calibri",
    title_bold=True,
)

# NSE Dark Blue Theme - For more contrast
_NSE_DARK_BLUE = Theme(
    description="Deep blue, board-ready",
    category="nse",
    best_for="Board and leadership",
    name="nse_dark_blue",
    label="NSE Dark Blue",
    bg_color="#FFFFFF",
    title_color="#002244",           # Very deep NSE blue
    subtitle_color="#0055AA",        # Medium NSE blue
    body_color="#333333",
    accent_color="#0055AA",
    secondary_accent="#0077CC",
    muted_color="#555555",
    cover_color="#1A1F5C",
    data_palette=(
        "#002244", "#0055AA", "#0077CC", "#0099EE", "#33BBFF", "#66CCFF",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
)

# NSE Professional Theme - Corporate neutral with NSE branding
_NSE_PROFESSIONAL = Theme(
    description="Bold accent on white",
    category="nse",
    best_for="Strategy and proposals",
    name="nse_professional",
    label="NSE Professional",
    bg_color="#FFFFFF",
    title_color="#1A1A2E",           # Dark navy
    subtitle_color="#16213E",        # Deep blue
    body_color="#333333",
    accent_color="#E94560",          # NSE red accent
    secondary_accent="#0F3460",      # Dark blue
    muted_color="#666666",
    cover_color="#1A1F5C",
    data_palette=(
        "#1A1A2E", "#16213E", "#E94560", "#0F3460", "#533483", "#E6E6E6",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_bold=True,
)
_NSE_CORPORATE = Theme(
    description="Navy cover, orange and red accents",
    category="nse",
    best_for="Internal and regulatory decks",
    name="nse_corporate",
    label="NSE Corporate",
    bg_color="#F4F5FB",
    title_color="#1A1F5C",           # deep navy headings
    subtitle_color="#5A6278",
    body_color="#1E243A",
    accent_color="#E86A17",          # orange section labels / emphasis
    secondary_accent="#C4281C",      # brand red (footer strip)
    muted_color="#6B7280",
    card_color="#DADDF0",
    card_border="#B4BADF",
    accent_text_color="#A84300",
    data_palette=(
        "#1A1F5C", "#E86A17", "#C4281C", "#F0B42E", "#2A2F7A", "#EEF1F6",
    ),
    title_font="Calibri",
    body_font="Calibri",
    title_slide_title_pt=40,
    title_slide_subtitle_pt=16,
    action_title_pt=26,
    body_pt=13,
    bullet_pt=13,
    title_bold=True,
    dark_mode=False,
    use_accent_bar=False,            # NSE content slides use orange label, not left bar
)

# NSE Indigo — palette + type system shared by the NSE reference decks
# (NSE AI Program, Technology ADM-HOD, Advisory Partner Evaluation).
_NSE_INDIGO = Theme(
    description="Purple cover, teal and orange accents",
    category="nse",
    best_for="Leadership and program reviews",
    name="nse_indigo",
    label="NSE Indigo",
    bg_color="#F1F2FB",
    title_color="#302565",           # indigo headings
    subtitle_color="#E66F25",        # orange kicker / subtitle
    body_color="#2A2440",            # ink body text
    accent_color="#302565",
    secondary_accent="#E66F25",
    muted_color="#6E687F",
    card_color="#C6CBEC",
    card_border="#A9B0DE",
    data_palette=(
        "#1E6470", "#5B3E8C", "#302565", "#E66F25", "#ECAE0E", "#9A93B0",
    ),
    title_font="Poppins",
    body_font="Calibri",
    title_slide_title_pt=46,
    title_slide_subtitle_pt=26,
    section_divider_title_pt=40,
    action_title_pt=27,
    subtitle_pt=15,
    body_pt=13,
    bullet_pt=13,
    caption_pt=9,
    table_header_pt=13,
    table_body_pt=11,
    stat_number_pt=40,
    title_bold=True,
    dark_mode=False,
    use_accent_bar=False,
    design="indigo",
)

_THEMES: Dict[str, Theme] = {
    t.name: t for t in (
        _MCKINSEY_BLUE, _BCG_GREEN, _BAIN_RED, _CORPORATE_NEUTRAL,
        _LIGHT_NEUTRAL, _DARK_NEUTRAL, _STARTUP_DARK,
        _NSE_BLUE, _NSE_DARK_BLUE, _NSE_PROFESSIONAL, _NSE_CORPORATE, _NSE_INDIGO,
    )
}

DEFAULT_THEME = "nse_corporate"

# Themes offered in the picker. Keep in sync with FALLBACK_TEMPLATES in the
# frontend (lib/ppt-templates.ts). Ids are stored in saved decks: relabel, don't rename.
SELECTABLE_THEMES: Tuple[str, ...] = (
    "nse_corporate", "nse_blue", "nse_indigo", "bcg_green", "bain_red",
    "light_neutral", "dark_neutral",
)

# Near-duplicate theme -> the selectable theme it resembles.
_RETIRED_THEMES: Dict[str, str] = {
    "mckinsey_blue": "nse_blue",
    "corporate_neutral": "nse_blue",
    "nse_dark_blue": "nse_blue",
    "nse_professional": "bain_red",
    "startup_dark": "dark_neutral",
}
#DEFAULT_THEME = "nse_blue"


def get_theme(name: str) -> Theme:
    """Resolve theme name -> Theme. Unknown names fall back to default."""
    if not name:
        return _THEMES[DEFAULT_THEME]
    key = name.strip().lower().replace("-", "_").replace(" ", "_")
    return _THEMES.get(key, _THEMES[DEFAULT_THEME])


def all_theme_names() -> Tuple[str, ...]:
    return tuple(_THEMES.keys())


def canonical_theme(name: str) -> str:
    """Map a retired theme id to its selectable replacement; other names pass through."""
    return _RETIRED_THEMES.get(name, name)


def find_theme(name: str) -> str:
    """Selectable theme id for an id or display label ("NSE Green"); "" when unknown."""
    key = (name or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key in _THEMES:
        return canonical_theme(key)
    for theme_id in SELECTABLE_THEMES:
        if _THEMES[theme_id].label.lower().replace(" ", "_") == key:
            return theme_id
    return ""


def theme_label(name: str) -> str:
    return get_theme(name).label


# ── Color helpers ──────────────────────────────────────────────────────────


def hex_to_rgb_tuple(value: str) -> Tuple[int, int, int]:
    """Hex string '#RRGGBB' -> (r, g, b). Tolerant of missing '#'."""
    h = (value or "#000000").lstrip("#").strip()
    if len(h) != 6:
        return (0x33, 0x33, 0x33)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (0x33, 0x33, 0x33)
