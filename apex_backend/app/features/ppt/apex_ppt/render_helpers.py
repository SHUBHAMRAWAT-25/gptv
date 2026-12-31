"""Drawing helpers shared by the slide layouts: slide geometry, colours, text fitting, title bar, footer, NSE logo.

Moved out of renderer.py unchanged; renderer.py re-imports every name here.
"""
from __future__ import annotations

import os
from typing import Any, List, Optional, Tuple
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt
from . import render_config as _render_config
from .themes import Theme, hex_to_rgb_tuple


def _slide_master_background_visible() -> bool:
    """When True, full-slide solid fills are skipped so the base .pptx master shows through."""
    return bool(getattr(_render_config, "PRESERVE_BASE_SLIDE_MASTERS", True))


SLIDE_W = Inches(13.333)


SLIDE_H = Inches(7.5)


MARGIN_X = Inches(0.6)


MARGIN_TOP = Inches(0.45)


TITLE_HEIGHT = Inches(0.88)


ACCENT_BAR_W = Inches(0.12)


CONTENT_TOP = Inches(1.48)


CONTENT_BOTTOM = Inches(6.86)


FOOTER_H = Inches(0.28)


def _int_coord(val: Any) -> int:
    """Ensure coordinates and dimensions are integer EMUs for OpenXML compliance."""
    if val is None:
        return 0
    return int(round(float(val)))


def _rgb(hex_: str) -> RGBColor:
    r, g, b = hex_to_rgb_tuple(hex_)
    return RGBColor(r, g, b)


def _text_on(fill_hex: str) -> str:
    """Black or white, whichever reads better on ``fill_hex``."""
    r, g, b = hex_to_rgb_tuple(fill_hex)
    return "#1A1A1A" if 0.299 * r + 0.587 * g + 0.114 * b > 150 else "#FFFFFF"


def _fill_shape(shape, hex_color: str) -> None:
    fill = shape.fill
    fill.solid()
    fill.fore_color.rgb = _rgb(hex_color)


def _soften_large_corners(slide, radius=Inches(0.14)) -> None:
    """Give big rounded boxes one small corner radius (PowerPoint's default grows with the box)."""
    for shape in slide.shapes:
        if shape.shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE or shape.auto_shape_type != MSO_SHAPE.ROUNDED_RECTANGLE:
            continue
        short_side = min(shape.width, shape.height)
        if short_side >= Inches(0.9):
            shape.adjustments[0] = min(shape.adjustments[0], radius / short_side)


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
    from app.shared.paths import pptx_templates_dir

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
    return theme.name in ("nse", "nse_dark", "nse_blue", "nse_dark_blue", "nse_professional")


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

    # Prefer complete text: use the largest font at which every bullet fits whole.
    for size in range(int(size_pt), min_size_pt - 1, -1):
        cpl = _chars_per_line(width, size)
        max_lines = _max_lines_for_height(height, size, line_spacing=1.32)
        needed = sum(len(_wrap_text_to_lines(f"• {it}", max(6, cpl - 2))) for it in cleaned)
        if needed <= max_lines:
            return cleaned, size

    # Genuine overflow even at the minimum font: shorten long bullets.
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
            color_hex=theme.accent_text,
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
            from app.shared.paths import pptx_templates_dir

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
    box_fill = theme.secondary_accent if not theme.dark_mode else theme.accent_color
    _fill_shape(box, box_fill)
    _no_line(box)
    text_color = _text_on(box_fill)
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
    # Prefer complete text: only shorten when the bullets cannot fit whole.
    whole = [t for t in (" ".join(str(raw or "").split()) for raw in points) if t][:max_points]
    for size in range(int(size_pt), 8, -1):
        cpl = _chars_per_line(width, size)
        max_lines = _max_lines_for_height(height, size, line_spacing=1.2)
        if whole and sum(len(_wrap_text_to_lines(f"• {t}", cpl)) for t in whole) <= max_lines:
            return whole, size

    cleaned: List[str] = []
    for raw in points:
        t = " ".join(str(raw or "").split())
        if not t:
            continue
        if len(t) > max_chars:
            t = t[:max_chars].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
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
