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
from .render_helpers import (  # noqa: F401  (moved; re-exported here)
    _slide_master_background_visible,
    SLIDE_W,
    SLIDE_H,
    MARGIN_X,
    MARGIN_TOP,
    TITLE_HEIGHT,
    ACCENT_BAR_W,
    CONTENT_TOP,
    CONTENT_BOTTOM,
    FOOTER_H,
    _int_coord,
    _rgb,
    _fill_shape,
    _no_fill,
    _soften_large_corners,
    _no_line,
    _NSE_LOGO_CANDIDATES,
    _NSE_COVER_BASE,
    _NSE_COVER_MID,
    _NSE_COVER_DEEP,
    _nse_assets_dir,
    _NSE_LOGO_LEFT,
    _NSE_LOGO_TOP,
    _NSE_LOGO_H,
    _NSE_STRIP,
    _resolve_nse_logo_path,
    _is_nse_theme,
    _is_nse_branded,
    _slide_has_nse_wordmark,
    _ensure_nse_logo,
    _add_nse_wordmark,
    _add_nse_multicolor_strip,
    _add_nse_logo_and_footer,
    _set_para,
    _format_bullet_with_lead_in,
    _emu_to_inches,
    _truncate_at_word,
    _chars_per_line,
    _max_lines_for_height,
    _wrap_text_to_lines,
    _fit_plain_text,
    _fit_bullet_items,
    _render_fitted_bullets,
    _add_text_box,
    _set_background,
    _add_title_bar,
    _add_nse_logo,
    _add_footer,
    _add_page_number,
    _add_insight_annotation,
    _clip_bullets_for_box,
)
from .layouts_text import (  # noqa: F401  (moved; re-exported here)
    _render_title_slide,
    _render_section_divider,
    _render_executive_summary,
    _render_title_body,
    _render_title_bullets,
    _render_two_column,
    _render_comparison,
    _render_three_column_cards,
    _render_image_left_text_right,
    _render_quote_callout,
    _render_recommendation_card,
    _render_closing_slide,
)
from .layouts_diagrams import (  # noqa: F401  (moved; re-exported here)
    _render_four_box_matrix,
    _render_ansoff_matrix,
    _render_swot_matrix,
    _render_timeline,
    _render_process_flow,
    _render_pyramid,
    _render_stat_cards,
    _render_fishbone_diagram,
)
from .layouts_charts import (  # noqa: F401  (moved; re-exported here)
    _add_category_chart,
    _render_bar_chart_slide,
    _render_line_chart_slide,
    _render_pie_donut_slide,
    _render_waterfall_chart,
    _fill_table_cell_background,
    _style_table_cell_text,
    _render_table_like,
    _score_color,
    _render_data_table,
    _render_heat_map,
    _render_scorecard,
    _render_appendix_data,
    _render_mekko_chart,
)

logger = logging.getLogger(__name__)


# ── Slide geometry (16:9) ──────────────────────────────────────────────────
# 13.333" x 7.5" at 914400 EMU/inch.


# ── Small helpers ─────────────────────────────────────────────────────────


# ── Common slide chrome (title bar, accent bar, footer) ────────────────────


# ── Layout renderers ───────────────────────────────────────────────────────
# Each renderer takes (slide, data, theme) and paints shapes. They don't
# return anything — the slide object itself is mutated.


# ── Chart rendering ────────────────────────────────────────────────────────


# ── Tables (data_table, heat_map, scorecard, appendix_data) ────────────────


# ── Fishbone, Mekko ────────────────────────────────────────────────────────


# ── Hybrid layouts ─────────────────────────────────────────────────────────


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
        if not adaptive:
            _soften_large_corners(slide)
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

