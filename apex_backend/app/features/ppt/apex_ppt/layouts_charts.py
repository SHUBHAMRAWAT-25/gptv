"""Chart and table slide layouts: bar, line, pie, waterfall, mekko, data table, heat map, scorecard, appendix.

Moved out of renderer.py unchanged; renderer.py re-imports every name here.
"""
from __future__ import annotations

from typing import Any, Dict, Optional
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt
from .themes import Theme
from app.features.ppt.apex_ppt.render_helpers import (
    SLIDE_W,
    MARGIN_X,
    CONTENT_TOP,
    CONTENT_BOTTOM,
    _rgb,
    _fill_shape,
    _no_line,
    _set_para,
    _truncate_at_word,
    _add_text_box,
    _set_background,
    _add_title_bar,
    _add_insight_annotation,
)


def _add_category_chart(
    slide, chart_kind: int, chart_data: CategoryChartData,
    *, left, top, width, height, theme: Theme, title: Optional[str] = None,
    number_format: Optional[str] = None,
):
    chart_shape = slide.shapes.add_chart(chart_kind, left, top, width, height, chart_data)
    chart = chart_shape.chart
    # Axis, legend and data-label text; PowerPoint's default black is unreadable on dark slides.
    chart.font.name = theme.body_font
    chart.font.size = Pt(12)
    chart.font.color.rgb = _rgb(theme.body_color)
    if chart_kind != XL_CHART_TYPE.DOUGHNUT:
        chart.value_axis.has_major_gridlines = True
        chart.value_axis.major_gridlines.format.line.color.rgb = _rgb(theme.card_border)
        chart.value_axis.format.line.color.rgb = _rgb(theme.card_border)
        chart.category_axis.format.line.color.rgb = _rgb(theme.card_border)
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
        zebra_a, zebra_b = theme.bg_color, theme.card_color
        body_text = theme.body_color

    for c, h in enumerate(headers):
        cell = t.cell(0, c)
        cell.text = h[:60]
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        _fill_table_cell_background(cell, theme.title_color if not theme.dark_mode else theme.card_border)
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
