from __future__ import annotations

import io
import logging
import os
import re
import time
import zipfile
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

"""
Layout renderer (Stage 7).

Maps each slide dict onto python-pptx shapes with pixel-precise (EMU)
positions. The renderer is deterministic and theme-aware: given the
same inputs it always produces the same .pptx.

Design philosophy:
  - Default: start from a blank 16:9 presentation. Optionally set
    ``APEX_PPT_BASE_TEMPLATE`` to a .pptx path to load **slide masters**
    (fonts, backgrounds, theme) from your corporate template; we still
    draw content on a blank layout. Use 16:9 (13.333" x 7.5") for correct
    geometry — dimensions are normalized to match our layout constants.
  - Do not rely on placeholder layouts — draw every shape explicitly.
    This eliminates the "placeholder got overridden by master" class of
    bug that plagues template-based approaches.
  - Every shape uses explicit EMU coordinates derived from a single set
    of layout constants (SLIDE_W, SLIDE_H, MARGIN). Changing the slide
    ratio is a one-line edit.
  - Theme colors are applied after shape placement via Theme-driven fills
    and font specs.

The public API is `render_deck(deck_state) -> bytes`. Everything else is
internal. No caller should import private _render_* helpers.
"""
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

from . import render_config as _render_config
from . import trace as ppt_trace
from .schemas import normalize_layout
from .state import DeckState
from .themes import Theme, get_theme, hex_to_rgb_tuple, all_theme_names

logger = logging.getLogger(__name__)


def _slide_master_background_visible() -> bool:
    """When True, full-slide solid fills are skipped so the base .pptx master shows through."""
    return bool(getattr(_render_config, "PRESERVE_BASE_SLIDE_MASTERS", True))


# ── Slide geometry (16:9) ──────────────────────────────────────────────────
# 13.333" x 7.5" at 914400 EMU/inch.

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

MARGIN_X = Inches(0.6)
MARGIN_TOP = Inches(0.45)
TITLE_HEIGHT = Inches(0.88)
ACCENT_BAR_W = Inches(0.12)
CONTENT_TOP = Inches(1.48)
CONTENT_BOTTOM = Inches(6.86)
FOOTER_H = Inches(0.28)


# ── Small helpers ─────────────────────────────────────────────────────────


def _int_coord(val: Any) -> int:
    """Ensure coordinates and dimensions are integer EMUs for OpenXML compliance."""
    if val is None:
        return 0
    return int(round(float(val)))


def _rgb(hex_: str) -> RGBColor:
    r, g, b = hex_to_rgb_tuple(hex_)
    return RGBColor(r, g, b)


def _fill_shape(shape, hex_color: str) -> None:
    fill = shape.fill
    fill.solid()
    fill.fore_color.rgb = _rgb(hex_color)


def _no_fill(shape) -> None:
    try:
        shape.fill.background()
    except Exception:
        pass


def _no_line(shape) -> None:
    try:
        shape.line.fill.background()
    except Exception:
        pass


# NSE Branding Constants
_NSE_LOGO_CANDIDATES = (
    "nse_logo.png",
    "nse logo.png",
    "NSELogoOnly.png",
    "nse_mark.png",
)

# NSE Cover Colors (from SCOT reference image 1)
_NSE_COVER_BASE = "#1A1F5C"      # Dark navy base
_NSE_COVER_MID = "#2A2F7A"       # Medium navy for highlights
_NSE_COVER_DEEP = "#121640"      # Deep navy for edges

def _nse_assets_dir() -> str:
    from apex_backend.libs.paths import pptx_templates_dir

    return str(pptx_templates_dir() / "assets")

_NSE_LOGO_LEFT = Inches(11.35)   # top-right
_NSE_LOGO_TOP = Inches(0.30)
_NSE_LOGO_H = Inches(0.42)

_NSE_STRIP = ("#1A1F5C", "#C4281C", "#E86A17", "#F0B42E")

def _resolve_nse_logo_path() -> Optional[str]:
    """Resolve NSE logo path by checking multiple candidate filenames."""
    assets_dir = _nse_assets_dir()
    for name in _NSE_LOGO_CANDIDATES:
        path = os.path.join(assets_dir, name)
        if os.path.isfile(path):
            return path
    return None

def _is_nse_theme(theme: Theme) -> bool:
    """Check if the theme is an NSE theme."""
    return theme.name in ("nse", "nse_dark", "nse_blue", "nse_dark_blue", "nse_corporate", "nse_professional")


def _is_nse_branded(theme: Theme) -> bool:
    """Every theme carries the NSE logo + "NSE" wordmark (NSE-only colours and
    strip stay limited to _is_nse_theme)."""
    return True


def _slide_has_nse_wordmark(slide) -> bool:
    """True when the slide already shows the 'NSE' wordmark text."""
    for shp in slide.shapes:
        if getattr(shp, "has_text_frame", False) and shp.text_frame.text.strip() == "NSE":
            return True
    return False

def _ensure_nse_logo() -> Optional[str]:
    """Ensure NSE logo is available, return path or None."""
    return _resolve_nse_logo_path()

def _add_nse_wordmark(slide, left, top, *, text_hex: str, theme: Theme, mark_h=Inches(0.42)) -> None:
    """Place NSE logo.png (gem) + NSE wordmark text."""
    logo = _ensure_nse_logo()
    text_left = left
    if logo:
        slide.shapes.add_picture(logo, left, top, height=mark_h)
        text_left = left + mark_h + Inches(0.08)
    _add_text_box(
        slide,
        left=text_left,
        top=top + Inches(0.02),
        width=Inches(1.2),
        height=mark_h,
        text="NSE",
        theme=theme,
        font_name=theme.title_font,
        size_pt=24,
        color_hex=text_hex,
        bold=True,
    )

def _add_nse_multicolor_strip(slide, *, y=None) -> None:
    """Add NSE multicolor strip to the bottom of the slide."""
    y = y if y is not None else SLIDE_H - Inches(0.48)
    fracs = (0.12, 0.18, 0.22, 0.48)
    x = 0
    h = Inches(0.09)

    for color, frac in zip(_NSE_STRIP, fracs):
        w = int(SLIDE_W * frac)
        rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
        _fill_shape(rect, color)
        _no_line(rect)
        x += w

def _add_nse_logo_and_footer(slide, theme, *, wordmark_hex: str, footer_label_hex: str) -> None:
    """Add NSE logo and footer to the slide."""
    # Add NSE wordmark in top-right corner
    _add_nse_wordmark(slide, _NSE_LOGO_LEFT, _NSE_LOGO_TOP, text_hex=wordmark_hex, theme=theme, mark_h=_NSE_LOGO_H)

    # Add NSE multicolor strip at the bottom
    _add_nse_multicolor_strip(slide)

    # Add footer text
    _add_footer(slide, "Confidential - National Stock Exchange of India", theme)

def _set_para(
    p,
    *,
    font_name: str,
    size_pt: int,
    color_hex: str,
    bold: bool = False,
    italic: bool = False,
    align: Optional[int] = None,
) -> None:
    if align is not None:
        p.alignment = align
    if p.runs:
        for r in p.runs:
            r.font.name = font_name
            r.font.size = Pt(size_pt)
            r.font.bold = bold
            r.font.italic = italic
            r.font.color.rgb = _rgb(color_hex)
    else:
        p.font.name = font_name
        p.font.size = Pt(size_pt)
        p.font.bold = bold
        p.font.italic = italic
        try:
            p.font.color.rgb = _rgb(color_hex)
        except Exception:
            pass


def _format_bullet_with_lead_in(p, text: str, theme: Theme, size_pt: int) -> None:
    """Format a bullet with bold consulting lead-in if ': ' is present."""
    clean = str(text or "").strip()
    if clean.startswith("• "):
        clean = clean[2:].strip()
    if ": " in clean:
        lead, rest = clean.split(": ", 1)
        r1 = p.add_run()
        r1.text = "•  " + lead + ": "
        r1.font.name = theme.body_font
        r1.font.size = Pt(size_pt)
        r1.font.bold = True
        r1.font.color.rgb = _rgb(theme.title_color)

        r2 = p.add_run()
        r2.text = rest
        r2.font.name = theme.body_font
        r2.font.size = Pt(size_pt)
        r2.font.bold = False
        r2.font.color.rgb = _rgb(theme.body_color)
    else:
        p.text = f"•  {clean}"
        _set_para(p, font_name=theme.body_font, size_pt=size_pt, color_hex=theme.body_color)

def _emu_to_inches(val) -> float:
    """Convert EMU / Length / int to inches."""
    try:
        return float(val) / 914400.0
    except Exception:
        return float(val or 0)


def _truncate_at_word(text: str, budget: int) -> str:
    """Truncate text cleanly at a word boundary and append ellipsis."""
    raw = " ".join(str(text or "").split())
    if len(raw) <= budget:
        return raw
    if budget <= 4:
        return raw[:max(1, budget)]
    cut = raw[: budget - 1]
    sp = cut.rfind(" ")
    if sp >= max(4, int(budget * 0.55)):
        cut = cut[:sp]
    return cut.rstrip(" .,;:") + "…"


def _chars_per_line(width, size_pt: int, *, bold: bool = False) -> int:
    """Conservative average character capacity for proportional fonts in a box."""
    w_in = max(0.35, _emu_to_inches(width) - 0.16)
    factor = 0.60 if bold else 0.55
    char_w_in = max(0.055, (size_pt * factor) / 72.0)
    return max(6, int(w_in / char_w_in))


def _max_lines_for_height(height, size_pt: int, *, line_spacing: float = 1.25) -> int:
    h_in = max(0.15, _emu_to_inches(height) - 0.12)
    line_h_in = max(0.14, (size_pt * line_spacing) / 72.0)
    return max(1, int(h_in / line_h_in))


def _wrap_text_to_lines(text: str, chars_per_line: int) -> List[str]:
    """Word-wrap plain text into visual lines (approx)."""
    out: List[str] = []
    for para in str(text or "").split("\n"):
        words = para.split()
        if not words:
            out.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            if len(cur) + 1 + len(w) <= chars_per_line:
                cur = f"{cur} {w}"
            else:
                out.append(cur)
                cur = w
        out.append(cur)
    return out or [""]


def _fit_plain_text(
    text: str,
    *,
    width,
    height,
    size_pt: int,
    min_size_pt: int = 9,
    bold: bool = False,
) -> Tuple[str, int]:
    """Shrink font and/or cleanly truncate at word boundary so plain text fits inside a box."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return "", size_pt

    size = int(size_pt)
    while size >= min_size_pt:
        cpl = _chars_per_line(width, size, bold=bold)
        max_lines = _max_lines_for_height(height, size)
        lines = _wrap_text_to_lines(raw, cpl)
        if len(lines) <= max_lines:
            return raw, size
        if size > min_size_pt:
            size -= 1
            continue
        kept = " ".join(lines[:max_lines]).rstrip()
        return _truncate_at_word(raw, len(kept)) if len(kept) < len(raw) else raw, size

    cpl = _chars_per_line(width, min_size_pt, bold=bold)
    max_lines = _max_lines_for_height(height, min_size_pt)
    lines = _wrap_text_to_lines(raw, cpl)[:max_lines]
    kept = " ".join(lines).rstrip()
    return _truncate_at_word(raw, len(kept)) if len(kept) < len(raw) else raw, min_size_pt


def _fit_bullet_items(
    items: List[str],
    *,
    width,
    height,
    size_pt: int,
    min_size_pt: int = 8,
    max_items: int = 8,
) -> Tuple[List[str], int]:
    """Fit a bullet list into a box by shrinking font and dropping/truncating overflow items."""
    cleaned = [str(x).strip() for x in items if str(x).strip()][:max_items]
    if not cleaned:
        return [], size_pt

    size = int(size_pt)
    while size >= min_size_pt:
        cpl = _chars_per_line(width, size)
        max_lines = _max_lines_for_height(height, size, line_spacing=1.32)
        used = 0
        kept: List[str] = []
        for it in cleaned:
            wrapped = _wrap_text_to_lines(f"• {it}", max(6, cpl - 2))
            if len(wrapped) > 3:
                budget = max(16, cpl * 3 - 5)
                it = _truncate_at_word(it, budget)
                wrapped = _wrap_text_to_lines(f"• {it}", max(6, cpl - 2))
            lines_needed = max(1, len(wrapped))
            if used + lines_needed > max_lines and kept:
                break
            if used + lines_needed > max_lines and not kept:
                budget = max(16, cpl * max_lines - 5)
                kept.append(_truncate_at_word(it, budget))
                used = max_lines
                break
            kept.append(it)
            used += lines_needed

        if len(kept) == len(cleaned) and used <= max_lines:
            return kept, size
        if size == min_size_pt:
            return kept or cleaned[:1], size
        size -= 1

    return cleaned[:1], min_size_pt


def _render_fitted_bullets(
    slide,
    *,
    left,
    top,
    width,
    height,
    items: List[str],
    theme: Theme,
    size_pt: int = 12,
    min_size_pt: int = 8,
    max_items: int = 6,
    space_before_pt: int = 4,
):
    """Render bullets auto-fitted to the container bounds with bold lead-ins."""
    kept, use_size = _fit_bullet_items(
        items,
        width=width,
        height=height,
        size_pt=size_pt,
        min_size_pt=min_size_pt,
        max_items=max_items,
    )
    tb = slide.shapes.add_textbox(
        _int_coord(left), _int_coord(top), _int_coord(width), _int_coord(height)
    )
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    try:
        from pptx.enum.text import MSO_AUTO_SIZE
        tf.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    except Exception:
        pass

    if not kept:
        return tb

    for idx, item in enumerate(kept):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        if idx > 0 and space_before_pt:
            p.space_before = Pt(space_before_pt)
        _format_bullet_with_lead_in(p, item, theme, use_size)
    return tb

def _add_text_box(
    slide,
    *,
    left,
    top,
    width,
    height,
    text: str,
    theme: Theme,
    font_name: Optional[str] = None,
    size_pt: int = 14,
    color_hex: Optional[str] = None,
    bold: bool = False,
    italic: bool = False,
    align: Optional[int] = PP_ALIGN.LEFT,
    anchor: Optional[int] = MSO_ANCHOR.TOP,
    wrap: bool = True,
    fit: bool = False,
    min_size_pt: int = 9,
):
    display = str(text or "")
    use_size = int(size_pt)
    if fit and display.strip():
        display, use_size = _fit_plain_text(
            display, width=width, height=height, size_pt=use_size, min_size_pt=min_size_pt, bold=bold,
        )

    left = _int_coord(left)
    top = _int_coord(top)
    width = _int_coord(width)
    height = _int_coord(height)
    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame
    tf.word_wrap = wrap
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    tf.vertical_anchor = anchor or MSO_ANCHOR.TOP
    if fit:
        try:
            from pptx.enum.text import MSO_AUTO_SIZE
            tf.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
        except Exception:
            pass

    lines = str(display or "").split("\n") or [""]
    # First line populates the existing first paragraph so text_frame
    # doesn't end up with an empty leading paragraph.
    tf.text = lines[0]
    _set_para(
        tf.paragraphs[0],
        font_name=font_name or theme.body_font,
        size_pt=use_size,
        color_hex=color_hex or theme.body_color,
        bold=bold, italic=italic, align=align,
    )
    for ln in lines[1:]:
        p = tf.add_paragraph()
        p.text = ln
        _set_para(
            p,
            font_name=font_name or theme.body_font,
            size_pt=use_size,
            color_hex=color_hex or theme.body_color,
            bold=bold, italic=italic, align=align,
        )
    return tb


def _set_background(slide, hex_color: str) -> None:
    """Set the slide background to a solid color.

    python-pptx has no direct high-level API for this, so we add a
    full-bleed rectangle at the back of the z-order. It works reliably
    across viewers and avoids master-layout side effects.

    When ``render_config.PRESERVE_BASE_SLIDE_MASTERS`` is True (e.g. you load
    a corporate base .pptx and want its background graphics visible), this
    becomes a no-op.
    """
    if _slide_master_background_visible():
        return
    rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, SLIDE_H)
    _fill_shape(rect, hex_color)
    _no_line(rect)
    # Move to back so everything else renders on top.
    spTree = rect._element.getparent()
    spTree.remove(rect._element)
    spTree.insert(2, rect._element)


# ── Common slide chrome (title bar, accent bar, footer) ────────────────────


def _add_title_bar(slide, title: str, theme: Theme, *, kicker: str = "", include_accent_bar: bool = True) -> None:
    """Standard action-title header. Used by almost every layout."""
    if getattr(theme, "design", "classic") == "indigo":
        from .indigo_design import add_header

        add_header(slide, title, theme, dark=theme.dark_mode)
        return
    if include_accent_bar and theme.use_accent_bar:
        bar = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            MARGIN_X, MARGIN_TOP, ACCENT_BAR_W, TITLE_HEIGHT,
        )
        _fill_shape(bar, theme.accent_color)
        _no_line(bar)

    title_left = MARGIN_X + ACCENT_BAR_W + Inches(0.18) if (include_accent_bar and theme.use_accent_bar) else MARGIN_X
    # Reserve top-right logo space only when NSE theme wordmark is drawn
    right_limit = _NSE_LOGO_LEFT - Inches(0.30) if _is_nse_branded(theme) else (SLIDE_W - MARGIN_X)
    title_width = max(Inches(4.0), right_limit - title_left)

    top_offset = MARGIN_TOP
    kicker_clean = (kicker or "").strip().upper()
    has_kicker = bool(
        kicker_clean and kicker_clean not in (
            "EVIDENCE", "SITUATION", "COMPLICATION", "RESOLUTION", "COVER", "CLOSING", "DIVIDER", "APPENDIX", "NONE"
        )
    )
    if has_kicker:
        _add_text_box(
            slide,
            left=title_left, top=Inches(0.28),
            width=title_width, height=Inches(0.22),
            text=kicker_clean,
            theme=theme,
            font_name=theme.title_font,
            size_pt=10,
            color_hex=theme.accent_color,
            bold=True,
            anchor=MSO_ANCHOR.BOTTOM,
            fit=True,
            min_size_pt=8,
        )
        top_offset = Inches(0.50)

    _add_text_box(
        slide,
        left=title_left, top=top_offset,
        width=title_width, height=Inches(0.84) if has_kicker else TITLE_HEIGHT,
        text=title,
        theme=theme,
        font_name=theme.title_font,
        size_pt=theme.action_title_pt,
        color_hex=theme.title_color,
        bold=theme.title_bold,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True,
        min_size_pt=16,
    )

def _add_nse_logo(slide) -> None:
    """Add NSE logo to the top-right corner of the slide."""
    try:
        logo_path = _resolve_nse_logo_path()
        if not logo_path:
            from apex_backend.libs.paths import pptx_templates_dir

            logo_path = str(pptx_templates_dir() / "assets" / "nse_logo.png")
        if os.path.exists(logo_path):
            # Position logo in top-right corner
            logo_left = SLIDE_W - Inches(1.5)
            logo_top = MARGIN_TOP
            logo_width = Inches(1.2)
            logo_height = Inches(0.8)

            slide.shapes.add_picture(
                logo_path,
                logo_left,
                logo_top,
                width=logo_width,
                height=logo_height
            )
    except Exception:
        # If logo fails to load, silently continue
        pass


def _add_footer(slide, text: str, theme: Theme) -> None:
    if not text:
        return
    _add_text_box(
        slide,
        left=MARGIN_X, top=SLIDE_H - Inches(0.36),
        width=SLIDE_W - 2 * MARGIN_X - Inches(1.1), height=FOOTER_H,
        text=text,
        theme=theme,
        size_pt=theme.caption_pt,
        color_hex=theme.muted_color,
        align=PP_ALIGN.LEFT,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True,
        min_size_pt=8,
    )


def _add_page_number(slide, n: int, total: int, theme: Theme) -> None:
    _add_text_box(
        slide,
        left=SLIDE_W - MARGIN_X - Inches(0.95), top=SLIDE_H - Inches(0.36),
        width=Inches(0.95), height=FOOTER_H,
        text=f"{n} / {total}",
        theme=theme,
        size_pt=theme.caption_pt,
        color_hex=theme.muted_color,
        align=PP_ALIGN.RIGHT,
        anchor=MSO_ANCHOR.MIDDLE,
    )


def _add_insight_annotation(slide, text: str, theme: Theme, *, top, height=Inches(0.58)) -> None:
    """Callout box for 'so what' annotations on data slides with fitted text."""
    if not text:
        return
    if getattr(theme, "design", "classic") == "indigo":
        from .indigo_design import add_insight

        add_insight(slide, text, theme, top=top)
        return
    box_w = SLIDE_W - 2 * MARGIN_X
    box = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        MARGIN_X, _int_coord(top), _int_coord(box_w), _int_coord(height),
    )
    _fill_shape(box, theme.secondary_accent if not theme.dark_mode else theme.accent_color)
    _no_line(box)
    text_color = "#FFFFFF" if theme.dark_mode else "#1A1A1A"
    _add_text_box(
        slide,
        left=MARGIN_X + Inches(0.18), top=top + Inches(0.04),
        width=box_w - Inches(0.36), height=height - Inches(0.08),
        text=f"So what: {text}",
        theme=theme,
        font_name=theme.body_font,
        size_pt=theme.body_pt,
        color_hex=text_color,
        bold=True,
        anchor=MSO_ANCHOR.MIDDLE,
        fit=True,
        min_size_pt=8,
    )


# ── Layout renderers ───────────────────────────────────────────────────────
# Each renderer takes (slide, data, theme) and paints shapes. They don't
# return anything — the slide object itself is mutated.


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


def _clip_bullets_for_box(
    points: List[str],
    *,
    width,
    height,
    size_pt: int,
    max_points: int = 4,
    max_chars: int = 88,
) -> Tuple[List[str], int]:
    """Cap bullet count + length so SWOT / 2x2 boxes never spill past the frame."""
    cleaned: List[str] = []
    for raw in points:
        t = " ".join(str(raw or "").split())
        if not t:
            continue
        if len(t) > max_chars:
            t = t[: max_chars - 1].rstrip(" ,;:") + "…"
        cleaned.append(t)
        if len(cleaned) >= max_points:
            break
    if not cleaned:
        return [], size_pt

    # Estimate how many bullets fit; shrink font if needed.
    size = int(size_pt)
    min_size = 9
    box_w = width
    box_h = height
    while size >= min_size:
        cpl = _chars_per_line(box_w, size)
        max_lines = _max_lines_for_height(box_h, size, line_spacing=1.2)
        used = 0
        kept: List[str] = []
        for b in cleaned:
            need = max(1, len(_wrap_text_to_lines(f"• {b}", cpl)))
            if used + need > max_lines:
                break
            kept.append(b)
            used += need
        if kept:
            return kept, size
        size -= 1
    return cleaned[:1], min_size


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

    items = (data.get("timeline") or [])[:5]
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


# ── Chart rendering ────────────────────────────────────────────────────────


def _add_category_chart(
    slide, chart_kind: int, chart_data: CategoryChartData,
    *, left, top, width, height, theme: Theme, title: Optional[str] = None,
    number_format: Optional[str] = None,
):
    chart_shape = slide.shapes.add_chart(chart_kind, left, top, width, height, chart_data)
    chart = chart_shape.chart
    if number_format:
        # PDF data keeps its source precision (e.g. 125.50, not 125.5).
        try:
            chart.value_axis.tick_labels.number_format = number_format
            chart.value_axis.tick_labels.number_format_is_linked = False
        except Exception:
            pass
        for plot in chart.plots:
            plot.has_data_labels = True
            plot.data_labels.number_format = number_format
            plot.data_labels.number_format_is_linked = False
            plot.data_labels.show_value = True
    chart.has_title = bool(title)
    if title:
        chart.chart_title.text_frame.text = title
        for p in chart.chart_title.text_frame.paragraphs:
            _set_para(p, font_name=theme.title_font, size_pt=14, color_hex=theme.title_color, bold=True)
    try:
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
    except Exception:
        pass

    # Apply theme palette to series where possible.
    try:
        for i, series in enumerate(chart.series):
            color_hex = theme.data_palette[i % len(theme.data_palette)]
            try:
                series.format.fill.solid()
                series.format.fill.fore_color.rgb = _rgb(color_hex)
            except Exception:
                pass
            try:
                series.format.line.color.rgb = _rgb(color_hex)
            except Exception:
                pass
    except Exception:
        pass
    return chart


def _render_bar_chart_slide(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    chart = data.get("chart") or {}
    cats = [str(c) for c in (chart.get("categories") or ["A", "B", "C"])]
    series = chart.get("series") or [{"name": "Series A", "values": [1, 2, 3]}]

    cd = CategoryChartData()
    cd.categories = cats
    for s in series:
        values = s.get("values") or [0] * len(cats)
        values = (values + [0] * len(cats))[:len(cats)]
        cd.add_series(str(s.get("name") or "Series"), values)

    _add_category_chart(
        slide, XL_CHART_TYPE.COLUMN_CLUSTERED, cd,
        left=MARGIN_X, top=CONTENT_TOP,
        width=SLIDE_W - 2 * MARGIN_X,
        height=Inches(3.60),
        theme=theme,
        title=chart.get("title") if chart.get("source_reported") else None,
        number_format=chart.get("number_format"),
    )

    _add_text_box(
        slide,
        left=MARGIN_X, top=CONTENT_TOP + Inches(3.68),
        width=SLIDE_W - 2 * MARGIN_X, height=Inches(0.86),
        text=str(chart.get("analysis") or ""),
        theme=theme,
        size_pt=theme.body_pt, color_hex=theme.body_color,
        fit=True, min_size_pt=9,
    )

    _add_insight_annotation(slide, str(data.get("insight") or chart.get("annotation") or ""), theme, top=CONTENT_TOP + Inches(4.64), height=Inches(0.62))


def _render_line_chart_slide(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    chart = data.get("chart") or {}
    cats = [str(c) for c in (chart.get("categories") or ["Jan", "Feb", "Mar"])]
    series = chart.get("series") or [{"name": "Series A", "values": [1, 2, 3]}]

    cd = CategoryChartData()
    cd.categories = cats
    for s in series:
        values = (list(s.get("values") or []) + [0] * len(cats))[:len(cats)]
        cd.add_series(str(s.get("name") or "Series"), values)

    _add_category_chart(
        slide, XL_CHART_TYPE.LINE, cd,
        left=MARGIN_X, top=CONTENT_TOP,
        width=SLIDE_W - 2 * MARGIN_X,
        height=Inches(3.60),
        theme=theme,
        title=chart.get("title") if chart.get("source_reported") else None,
        number_format=chart.get("number_format"),
    )
    _add_text_box(
        slide,
        left=MARGIN_X, top=CONTENT_TOP + Inches(3.68),
        width=SLIDE_W - 2 * MARGIN_X, height=Inches(0.86),
        text=str(chart.get("analysis") or ""),
        theme=theme,
        size_pt=theme.body_pt, color_hex=theme.body_color,
        fit=True, min_size_pt=9,
    )

    _add_insight_annotation(slide, str(data.get("insight") or chart.get("annotation") or ""), theme, top=CONTENT_TOP + Inches(4.64), height=Inches(0.62))


def _render_pie_donut_slide(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    chart = data.get("chart") or {}
    cats = [str(c) for c in (chart.get("categories") or ["A", "B", "C"])][:7]
    series = chart.get("series") or [{"name": "Share", "values": [33, 33, 34]}]
    values = (list(series[0].get("values") or []) + [0] * len(cats))[:len(cats)]

    cd = CategoryChartData()
    cd.categories = cats
    cd.add_series(str(series[0].get("name") or "Share"), values)

    _add_category_chart(
        slide, XL_CHART_TYPE.DOUGHNUT, cd,
        left=MARGIN_X, top=CONTENT_TOP,
        width=Inches(6.2), height=Inches(4.45),
        theme=theme,
    )

    total = sum(values) or 1
    right_left = Inches(7.3)
    right_width = SLIDE_W - right_left - MARGIN_X
    top = CONTENT_TOP + Inches(0.2)
    row_step = min(0.55, 4.1 / max(1, len(cats)))
    for i, (cat, val) in enumerate(zip(cats, values)):
        pct = 100.0 * val / total
        y = top + Inches(row_step * i)
        swatch = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, right_left, y + Inches(0.06), Inches(0.24), Inches(0.24),
        )
        _fill_shape(swatch, theme.data_palette[i % len(theme.data_palette)])
        _no_line(swatch)
        _add_text_box(
            slide,
            left=right_left + Inches(0.34), top=y,
            width=right_width - Inches(0.34), height=Inches(max(0.34, row_step - 0.04)),
            text=f"{cat}: {pct:.1f}%",
            theme=theme,
            size_pt=theme.body_pt, color_hex=theme.body_color,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=9,
        )

    _add_insight_annotation(slide, str(data.get("insight") or chart.get("annotation") or ""), theme, top=CONTENT_TOP + Inches(4.64), height=Inches(0.62))


def _render_waterfall_chart(slide, data: Dict[str, Any], theme: Theme) -> None:
    """Approximate waterfall bridge chart using clustered columns."""
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    chart = data.get("chart") or {}
    cats = [str(c) for c in (chart.get("categories") or ["Start", "+Δ", "−Δ", "End"])]
    series = chart.get("series") or [{"name": "Bridge", "values": [100, 20, -10, 110]}]
    values = (list(series[0].get("values") or []) + [0] * len(cats))[:len(cats)]

    cd = CategoryChartData()
    cd.categories = cats
    cd.add_series(str(series[0].get("name") or "Bridge"), values)

    _add_category_chart(
        slide, XL_CHART_TYPE.COLUMN_CLUSTERED, cd,
        left=MARGIN_X, top=CONTENT_TOP,
        width=SLIDE_W - 2 * MARGIN_X,
        height=Inches(3.60),
        theme=theme,
    )
    _add_text_box(
        slide,
        left=MARGIN_X, top=CONTENT_TOP + Inches(3.68),
        width=SLIDE_W - 2 * MARGIN_X, height=Inches(0.86),
        text=str(chart.get("analysis") or ""),
        theme=theme,
        size_pt=theme.body_pt, color_hex=theme.body_color,
        fit=True, min_size_pt=9,
    )

    _add_insight_annotation(slide, str(data.get("insight") or chart.get("annotation") or ""), theme, top=CONTENT_TOP + Inches(4.64), height=Inches(0.62))


# ── Tables (data_table, heat_map, scorecard, appendix_data) ────────────────


def _fill_table_cell_background(cell, hex_color: str) -> None:
    """Table cells expose the same fill API as shapes; keep isolated for clarity."""
    try:
        fill = cell.fill
        fill.solid()
        fill.fore_color.rgb = _rgb(hex_color)
    except Exception:
        try:
            _fill_shape(cell, hex_color)
        except Exception:
            pass


def _style_table_cell_text(
    cell, *, theme: Theme, size_pt: int, color_hex: str, bold: bool = False,
    font_name: Optional[str] = None,
) -> None:
    """PowerPoint table styles sometimes default to light-on-dark runs; force readable colors."""
    fn = font_name or theme.body_font
    try:
        tf = cell.text_frame
        tf.word_wrap = True
        for p in tf.paragraphs:
            _set_para(
                p,
                font_name=fn,
                size_pt=size_pt,
                color_hex=color_hex,
                bold=bold,
            )
    except Exception:
        pass


def _render_table_like(slide, data: Dict[str, Any], theme: Theme, *, heat_map: bool = False) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    table = data.get("table") or {}
    headers = [str(h) for h in (table.get("headers") or [])][:5]
    rows = [[str(c) for c in (r or [])] for r in (table.get("rows") or [])][:7]
    if not headers and not rows:
        return
    if not headers and rows:
        headers = [f"Col {i+1}" for i in range(len(rows[0]))][:5]
    if headers:
        rows = [(r + [""] * len(headers))[:len(headers)] for r in rows]

    n_cols = max(1, len(headers))
    n_rows = 1 + len(rows)

    footnote = str(table.get("footnote") or "").strip()
    table_avail_h = CONTENT_BOTTOM - CONTENT_TOP - (Inches(0.45) if footnote else Inches(0.05))
    t_shape = slide.shapes.add_table(
        n_rows, n_cols,
        MARGIN_X, CONTENT_TOP,
        SLIDE_W - 2 * MARGIN_X, min(Inches(4.8), table_avail_h),
    )
    t = t_shape.table

    max_cell_chars = max([len(c) for r in rows for c in r] + [len(h) for h in headers] + [10])
    body_pt = theme.table_body_pt
    if n_rows >= 6 or max_cell_chars > 90:
        body_pt = max(9, theme.table_body_pt - 1)
    if n_rows >= 7 or max_cell_chars > 140:
        body_pt = 9

    if theme.dark_mode:
        zebra_a, zebra_b = "#2A2F3A", "#1B1E26"
        body_text = "#ECEFF4"
    else:
        zebra_a, zebra_b = "#FFFFFF", "#E8EBF0"
        body_text = theme.body_color

    for c, h in enumerate(headers):
        cell = t.cell(0, c)
        cell.text = h[:60]
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        _fill_table_cell_background(cell, theme.title_color)
        _style_table_cell_text(
            cell, theme=theme, size_pt=min(theme.table_header_pt, body_pt + 1), color_hex="#FFFFFF", bold=True,
            font_name=theme.title_font,
        )

    highlight_col = table.get("highlight_col")
    if isinstance(highlight_col, bool):
        highlight_col = None
    else:
        try:
            highlight_col = int(highlight_col) if highlight_col is not None else None
        except (TypeError, ValueError):
            highlight_col = None

    max_cell_len = max(60, int(360 / max(1, n_cols)))
    for r, row in enumerate(rows, start=1):
        shade_a = zebra_a if (r % 2 == 1) else zebra_b
        for c in range(n_cols):
            cell = t.cell(r, c)
            val = row[c] if c < len(row) else ""
            if len(val) > max_cell_len:
                val = _truncate_at_word(val, max_cell_len)
            cell.text = val
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            if heat_map:
                cell_color = _score_color(val, theme)
                if cell_color:
                    _fill_table_cell_background(cell, cell_color)
                    txt_color = "#FFFFFF"
                else:
                    _fill_table_cell_background(cell, shade_a)
                    txt_color = body_text
            elif highlight_col is not None and c == highlight_col:
                _fill_table_cell_background(cell, theme.secondary_accent)
                txt_color = body_text if not theme.dark_mode else "#0A0A0A"
            else:
                _fill_table_cell_background(cell, shade_a)
                txt_color = body_text

            _style_table_cell_text(cell, theme=theme, size_pt=body_pt, color_hex=txt_color, bold=False)

    if footnote:
        _add_text_box(
            slide,
            left=MARGIN_X, top=CONTENT_BOTTOM - Inches(0.38),
            width=SLIDE_W - 2 * MARGIN_X, height=Inches(0.36),
            text=footnote,
            theme=theme,
            size_pt=theme.caption_pt,
            color_hex=theme.muted_color,
            italic=True,
            anchor=MSO_ANCHOR.MIDDLE,
            fit=True, min_size_pt=8,
        )


def _score_color(val: str, theme: Theme) -> Optional[str]:
    """Map a RAG/numeric score string to a heat-map cell color."""
    s = str(val).strip().upper()
    mapping = {
        "R": "#CC3333", "RED": "#CC3333",
        "A": "#E6A23C", "AMBER": "#E6A23C", "YELLOW": "#E6A23C",
        "G": "#27AE60", "GREEN": "#27AE60",
    }
    if s in mapping:
        return mapping[s]
    try:
        v = float(s.strip("%"))
    except ValueError:
        return None
    if v >= 70:
        return "#27AE60"
    if v >= 40:
        return "#E6A23C"
    return "#CC3333"


def _render_data_table(slide, data: Dict[str, Any], theme: Theme) -> None:
    _render_table_like(slide, data, theme)


def _render_heat_map(slide, data: Dict[str, Any], theme: Theme) -> None:
    _render_table_like(slide, data, theme, heat_map=True)


def _render_scorecard(slide, data: Dict[str, Any], theme: Theme) -> None:
    _render_table_like(slide, data, theme, heat_map=True)


def _render_appendix_data(slide, data: Dict[str, Any], theme: Theme) -> None:
    _render_table_like(slide, data, theme)


# ── Fishbone, Mekko ────────────────────────────────────────────────────────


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


def _render_mekko_chart(slide, data: Dict[str, Any], theme: Theme) -> None:
    _set_background(slide, theme.bg_color)
    _add_title_bar(slide, data.get("action_title", ""), theme, kicker=data.get("kicker", ""))

    mek = data.get("mekko") or {}
    segments = mek.get("segments") or []
    if not segments:
        return

    area_left = MARGIN_X
    area_top = CONTENT_TOP
    area_width = SLIDE_W - 2 * MARGIN_X
    area_height = Inches(4.45)

    total_width_pct = sum(float(s.get("width_pct", 0)) or 0 for s in segments) or 100.0
    x = area_left
    for i, seg in enumerate(segments):
        seg_w = area_width * (float(seg.get("width_pct", 0)) / total_width_pct)
        _add_text_box(
            slide,
            left=x, top=area_top,
            width=seg_w, height=Inches(0.34),
            text=str(seg.get("label") or f"Seg {i+1}"),
            theme=theme,
            font_name=theme.title_font, size_pt=12,
            color_hex=theme.title_color, bold=True, align=PP_ALIGN.CENTER,
            fit=True, min_size_pt=8,
        )
        parts = seg.get("parts") or []
        total_parts = sum(float(p.get("pct", 0)) or 0 for p in parts) or 100.0
        y = area_top + Inches(0.36)
        for j, part in enumerate(parts):
            part_h = (area_height - Inches(0.36)) * (float(part.get("pct", 0)) / total_parts)
            rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, seg_w - Inches(0.02), part_h - Inches(0.02))
            _fill_shape(rect, theme.data_palette[(i + j) % len(theme.data_palette)])
            rect.line.color.rgb = _rgb(theme.bg_color)
            rect.line.width = Pt(0.75)
            if part_h > Inches(0.35):
                _add_text_box(
                    slide,
                    left=x + Inches(0.06), top=y + Inches(0.02),
                    width=seg_w - Inches(0.14), height=part_h - Inches(0.04),
                    text=f"{part.get('label','')} {part.get('pct','')}%",
                    theme=theme,
                    size_pt=theme.caption_pt,
                    color_hex="#FFFFFF", bold=True, anchor=MSO_ANCHOR.MIDDLE,
                    fit=True, min_size_pt=8,
                )
            y += part_h
        x += seg_w

    _add_insight_annotation(slide, str(data.get("insight") or ""), theme, top=CONTENT_TOP + Inches(4.64), height=Inches(0.62))


# ── Hybrid layouts ─────────────────────────────────────────────────────────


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


# ── Dispatcher ─────────────────────────────────────────────────────────────


RENDERERS = {
    "title_slide":          _render_title_slide,
    "section_divider":      lambda s, d, t, deck: _render_section_divider(s, d, t),
    "executive_summary":    lambda s, d, t, deck: _render_executive_summary(s, d, t),
    "title_body":           lambda s, d, t, deck: _render_title_body(s, d, t),
    "title_bullets":        lambda s, d, t, deck: _render_title_bullets(s, d, t),
    "two_column":           lambda s, d, t, deck: _render_two_column(s, d, t),
    "three_column_cards":   lambda s, d, t, deck: _render_three_column_cards(s, d, t),
    "comparison":           lambda s, d, t, deck: _render_comparison(s, d, t),
    "four_box_matrix":      lambda s, d, t, deck: _render_four_box_matrix(s, d, t),
    "ansoff_matrix":        lambda s, d, t, deck: _render_ansoff_matrix(s, d, t),
    "swot_matrix":          lambda s, d, t, deck: _render_swot_matrix(s, d, t),
    "timeline":             lambda s, d, t, deck: _render_timeline(s, d, t),
    "process_flow":         lambda s, d, t, deck: _render_process_flow(s, d, t),
    "pyramid":              lambda s, d, t, deck: _render_pyramid(s, d, t),
    "stat_cards":           lambda s, d, t, deck: _render_stat_cards(s, d, t),
    "kpi_dashboard":        lambda s, d, t, deck: _render_stat_cards(s, d, t),
    "bar_chart_slide":      lambda s, d, t, deck: _render_bar_chart_slide(s, d, t),
    "line_chart_slide":     lambda s, d, t, deck: _render_line_chart_slide(s, d, t),
    "pie_donut_slide":      lambda s, d, t, deck: _render_pie_donut_slide(s, d, t),
    "waterfall_chart":      lambda s, d, t, deck: _render_waterfall_chart(s, d, t),
    "chart_slide":          lambda s, d, t, deck: _render_bar_chart_slide(s, d, t),
    "data_table":           lambda s, d, t, deck: _render_data_table(s, d, t),
    "heat_map":             lambda s, d, t, deck: _render_heat_map(s, d, t),
    "scorecard":            lambda s, d, t, deck: _render_scorecard(s, d, t),
    "fishbone_diagram":     lambda s, d, t, deck: _render_fishbone_diagram(s, d, t),
    "mekko_chart":          lambda s, d, t, deck: _render_mekko_chart(s, d, t),
    "image_left_text_right":lambda s, d, t, deck: _render_image_left_text_right(s, d, t),
    "image_headline":       lambda s, d, t, deck: _render_image_left_text_right(s, d, t),
    "quote_callout":        lambda s, d, t, deck: _render_quote_callout(s, d, t),
    "recommendation_card":  lambda s, d, t, deck: _render_recommendation_card(s, d, t),
    "closing_slide":        lambda s, d, t, deck: _render_closing_slide(s, d, t),
    "appendix_data":        lambda s, d, t, deck: _render_appendix_data(s, d, t),
}


# ── Public API ────────────────────────────────────────────────────────────


def _resolve_base_template_path() -> str | None:
    """Order: code ``render_config`` → (optional) env → ``None`` for blank.

    Set ``render_config.IGNORE_ENV_BASE_TEMPLATE = True`` to use **only** the
    code path and never read ``APEX_PPT_BASE_TEMPLATE`` / ``PPT_BASE_TEMPLATE_PPTX``.
    """
    if not getattr(_render_config, "IGNORE_ENV_BASE_TEMPLATE", False):
        for key in ("APEX_PPT_BASE_TEMPLATE", "PPT_BASE_TEMPLATE_PPTX"):
            path = (os.environ.get(key) or "").strip()
            if path and os.path.isfile(path):
                return path
    p = getattr(_render_config, "BASE_TEMPLATE_PPTX", None)
    if isinstance(p, (str, os.PathLike)) and str(p).strip():
        s = os.path.normpath(str(p))
        if os.path.isfile(s):
            return s
    return None


def _presentation_with_optional_base_template() -> Presentation:
    """Load ``render_config`` / env base .pptx, or blank — or fail if required."""
    path = _resolve_base_template_path()
    if path:
        logger.info("[apex_ppt.renderer] using base template: %s", path)
        prs = Presentation(path)
    else:
        if getattr(_render_config, "REQUIRE_BASE_TEMPLATE", False):
            hint = getattr(_render_config, "BASE_TEMPLATE_PPTX", None)
            raise FileNotFoundError(
                "PPT base template is required (render_config.REQUIRE_BASE_TEMPLATE) but no "
                f"file was found. Set render_config.BASE_TEMPLATE_PPTX to a real .pptx, or add "
                f"that file. (Configured path: {hint!r})"
            )
        prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H
    return prs


def render_deck(deck: DeckState, *, footer_text: str = "") -> bytes:
    """Render a DeckState to .pptx bytes. Always succeeds — unknown
    layouts fall back to title_bullets rather than crashing.
    """
    prs = _presentation_with_optional_base_template()
    locked = getattr(_render_config, "LOCK_RENDER_THEME", None)
    if isinstance(locked, str) and locked.strip():
        if locked.strip() in all_theme_names():
            theme = get_theme(locked.strip())
        else:
            logger.warning(
                "[apex_ppt.renderer] LOCK_RENDER_THEME=%r is not a known theme; using deck.theme",
                locked,
            )
            theme = get_theme(deck.theme)
    else:
        theme = get_theme(deck.theme)

    indigo = getattr(theme, "design", "classic") == "indigo"
    if indigo:
        from . import indigo_design as _indigo
    from . import adaptive_renderer
    from .layout_engine import MANAGED_LAYOUTS, LayoutOverflow, plan_slide
    from .layout_checks import LayoutValidationError

    t_start = time.time()
    ppt_trace.trace("RENDER", "start", deck_theme=deck.theme or "-", render_theme=theme.name,
                    design=getattr(theme, "design", "classic"), slides=len(deck.slides))

    total = len(deck.slides)
    section_number = 0
    for i, slide_data in enumerate(deck.slides, start=1):
        raw_layout = str(slide_data.get("layout") or "two_column")
        if raw_layout in RENDERERS:
            layout = raw_layout
        else:
            layout = normalize_layout(raw_layout)
        if layout == "section_divider":
            section_number += 1
            slide_data = dict(slide_data)
            slide_data.setdefault("section_number", section_number)
        # Use blank layout — we draw everything explicitly.
        try:
            blank_layout = prs.slide_layouts[6]
        except IndexError:
            blank_layout = prs.slide_layouts[-1]
        slide = prs.slides.add_slide(blank_layout)

        # Measured layouts (text measured with real fonts, never truncated) are used
        # when the slide's content fits; otherwise the classic renderer draws it.
        adaptive = False
        if layout in MANAGED_LAYOUTS:
            try:
                plan_slide(slide_data, theme)
                adaptive = True
            except Exception as exc:
                ppt_trace.warn("RENDER", "measured layout did not fit; using classic renderer",
                               slide=i, layout=layout, reason=exc)

        # NSE branding: classic NSE themes get the wordmark + strip; NSE Indigo and
        # measured slides draw their own chrome.
        if layout != "title_slide" and not indigo and not adaptive and _is_nse_theme(theme):
            wordmark_color = "#FFFFFF" if (layout == "closing_slide" or getattr(theme, "dark_mode", False)) else theme.title_color
            _add_nse_wordmark(slide, _NSE_LOGO_LEFT, _NSE_LOGO_TOP, text_hex=wordmark_color, theme=theme, mark_h=_NSE_LOGO_H)
            _add_nse_multicolor_strip(slide)

        renderer = RENDERERS.get(layout) or RENDERERS.get(normalize_layout(layout), RENDERERS["title_bullets"])
        path = "classic"
        ctx_token = None
        if indigo:
            if layout in _indigo.RENDERERS:
                renderer = _indigo.RENDERERS[layout]
                path = "indigo"
            else:
                path = "classic+indigo-chrome"
            ctx_token = _indigo.set_slide_context(slide_data)
        if adaptive:
            renderer = adaptive_renderer.render_slide
            path = "measured:" + getattr(theme, "design", "classic")
        try:
            try:
                renderer(slide, slide_data, theme, deck)
            except Exception as exc:
                if not adaptive:
                    raise
                # Measured drawing or its post-draw check failed: clear the slide and
                # draw it the classic way, so the deck is still delivered.
                ppt_trace.warn("RENDER", "measured layout failed checks; redrawing classic",
                               slide=i, layout=layout, reason=exc)
                for shp in list(slide.shapes):
                    shp._element.getparent().remove(shp._element)
                classic = RENDERERS.get(layout) or RENDERERS["title_bullets"]
                if indigo and layout in _indigo.RENDERERS:
                    classic = _indigo.RENDERERS[layout]
                classic(slide, slide_data, theme, deck)
                path = "classic(fallback)"
        except Exception as exc:
            logger.exception("[apex_ppt.renderer] slide %s (%s) failed: %s", i, layout, exc)
            ppt_trace.warn("RENDER", "slide renderer crashed, drew error bullets", slide=i, layout=layout, error=exc)
            # Last-resort: render a bullet slide with the title + error.
            _render_title_bullets(slide, {
                "action_title": slide_data.get("action_title", "Render error"),
                "bullets": [f"Renderer error: {exc}"],
            }, theme)
        finally:
            if ctx_token is not None:
                _indigo.reset_slide_context(ctx_token)
        # Every slide of an NSE-branded deck shows the NSE logo WITH the "NSE"
        # wordmark beside it. Covers renderers that draw no chrome of their own
        # (indigo charts/tables/closing) and measured slides redrawn classic.
        if layout == "title_slide" and not indigo and not _is_nse_theme(theme) and _is_nse_branded(theme):
            # Non-NSE covers are dark: white mark in the top-right corner.
            _add_nse_wordmark(slide, _NSE_LOGO_LEFT, _NSE_LOGO_TOP, text_hex="#FFFFFF",
                              theme=theme, mark_h=_NSE_LOGO_H)
        if (indigo or _is_nse_branded(theme)) and layout != "title_slide" and not _slide_has_nse_wordmark(slide):
            dark_slide = (layout == "closing_slide" or getattr(theme, "dark_mode", False)
                          or (not indigo and layout == "section_divider")
                          or (indigo and not adaptive and layout in _indigo.DARK_LAYOUTS))
            _add_nse_wordmark(slide, _NSE_LOGO_LEFT, _NSE_LOGO_TOP,
                              text_hex="#FFFFFF" if dark_slide else theme.title_color,
                              theme=theme, mark_h=_NSE_LOGO_H)
        ppt_trace.trace("RENDER", "slide", slide=f"{i}/{total}", layout=layout, path=path,
                        variant=slide_data.get("layout_variant", "default"), shapes=len(slide.shapes))

        # Footer / page number — skip on title_slide and closing_slide
        if layout not in ("title_slide", "closing_slide"):
            notice = str(slide_data.get("data_notice") or "")
            slide_footer = " | ".join(x for x in (footer_text, notice) if x)
            if indigo:
                _indigo.add_footer(
                    slide, theme, deck, i,
                    dark=(not adaptive and layout in _indigo.DARK_LAYOUTS) or theme.dark_mode, note=slide_footer,
                )
            else:
                if slide_footer:
                    _add_footer(slide, slide_footer, theme)
                _add_page_number(slide, i, total, theme)

        # Speaker notes.
        notes = str(slide_data.get("speaker_notes") or "").strip()
        if notes:
            try:
                if slide.has_notes_slide or slide.notes_slide:
                    slide.notes_slide.notes_text_frame.text = notes[:4000]
            except Exception:
                pass

    # Ensure OpenXML schema compliance for Apple Keynote / strict OOXML parsers.
    # When python-pptx creates a notesMaster relationship, it omits <p:notesMasterIdLst>
    # in presentation.xml. Keynote/macOS strictly rejects this with "file format is invalid".
    try:
        notes_master_rid = None
        for rId, rel in prs.part.rels.items():
            if "notesMaster" in rel.reltype:
                notes_master_rid = rId
                break
        if notes_master_rid:
            found = False
            for child in prs.element:
                if child.tag.endswith("notesMasterIdLst"):
                    found = True
                    break
            if not found:
                from pptx.oxml import parse_xml
                xml_str = (
                    f'<p:notesMasterIdLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                    f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    f'<p:notesMasterId r:id="{notes_master_rid}"/>'
                    f'</p:notesMasterIdLst>'
                )
                elem = parse_xml(xml_str)
                if hasattr(prs.element, "sldMasterIdLst") and prs.element.sldMasterIdLst is not None:
                    idx = prs.element.index(prs.element.sldMasterIdLst)
                    prs.element.insert(idx + 1, elem)
                else:
                    prs.element.insert(0, elem)
    except Exception:
        pass

    buf = io.BytesIO()
    prs.save(buf)
    data = _sanitize_openxml_coordinates(buf.getvalue())
    ppt_trace.trace("RENDER", "done", theme=theme.name, slides=total, bytes=len(data),
                    took=f"{(time.time() - t_start) * 1000:.0f}ms")
    return data


def _sanitize_openxml_coordinates(data: bytes) -> bytes:
    """Sanitize OpenXML attributes in PPTX to guarantee integer ST_Coordinate compliance.

    Strict OpenXML parsers (like Apple Keynote, QuickLook, and Microsoft PowerPoint) reject
    presentations with floating-point coordinate or dimension attributes (e.g. cx="548640.0"
    or x="2292035.0") with 'The file format is invalid'. This pass ensures 100% compliance.
    """
    in_buf = io.BytesIO(data)
    out_buf = io.BytesIO()
    pattern = re.compile(rb'\b(x|y|cx|cy|dx|dy|marL|marR|marT|marB|distT|distB|distL|distR|h|w|l|t|r|b)=\"([0-9]+)\.[0-9]+\"')
    with zipfile.ZipFile(in_buf, "r") as zin:
        with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                content = zin.read(item.filename)
                if item.filename.endswith(".xml") or item.filename.endswith(".rels"):
                    content = pattern.sub(rb'\1="\2"', content)
                zout.writestr(item, content)
    return out_buf.getvalue()

