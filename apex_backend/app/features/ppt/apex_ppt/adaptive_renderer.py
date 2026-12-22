"""Draw measured slide plans using the existing theme and python-pptx primitives."""
from __future__ import annotations

from PIL import Image
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.util import Inches, Pt

from .layout_engine import plan_slide
from .text_measure import resolve_font


def render_slide(slide, data, theme, deck):
    from . import renderer as r
    plan = plan_slide(data, theme)
    r._set_background(slide, theme.bg_color)
    # NSE logo + wordmark on every theme.
    if r._is_nse_branded(theme) or getattr(theme, "design", "classic") == "indigo":
        r._add_nse_wordmark(slide, r._NSE_LOGO_LEFT, r._NSE_LOGO_TOP,
                           text_hex=theme.title_color, theme=theme, mark_h=r._NSE_LOGO_H)
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.6), Inches(plan.header.y),
                                 Inches(0.07), Inches(plan.header.h))
    r._fill_shape(bar, theme.accent_color)
    r._no_line(bar)
    accent_rgb = r.hex_to_rgb_tuple(theme.accent_color)
    colors = {"body": theme.body_color, "title": theme.title_color,
              "on_accent": "#111827" if sum(accent_rgb) > 440 else "#FFFFFF"}
    fills = {"soft": "#20293A" if theme.dark_mode else "#F3F5F9", "accent": theme.accent_color}
    for element in plan.elements:
        box = element.box
        rect = tuple(Inches(v) for v in (box.x, box.y, box.w, box.h))
        if element.kind == "image":
            # Preserve aspect ratio; never stretch supplied images to fill a box.
            with Image.open(element.text) as image:
                width, height = image.size
            scale = min(box.w / width, box.h / height)
            slide.shapes.add_picture(element.text, Inches(box.x + (box.w - width * scale) / 2),
                                     Inches(box.y + (box.h - height * scale) / 2),
                                     width=Inches(width * scale), height=Inches(height * scale))
            continue
        if element.kind != "text":
            shape_type = {"rounded": MSO_SHAPE.ROUNDED_RECTANGLE, "circle": MSO_SHAPE.OVAL,
                          "trapezoid": MSO_SHAPE.TRAPEZOID, "arrow": MSO_SHAPE.RIGHT_ARROW}[element.kind]
            shape = slide.shapes.add_shape(shape_type, *rect)
            shape.name = "apex-layout:" + element.key
            r._fill_shape(shape, fills.get(element.fill, theme.bg_color))
            r._no_line(shape)
            try:
                shape.shadow.inherit = False
            except AttributeError:
                pass
            if element.kind == "rounded":
                shape.adjustments[0] = 0.07
            if element.kind != "circle" or not element.text:
                continue
            tf = shape.text_frame
            tf.text = element.text
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            paragraph = tf.paragraphs[0]
            family, _ = resolve_font(element.style.font, element.style.bold)
            r._set_para(paragraph, font_name=family, size_pt=element.style.size,
                        color_hex=colors[element.color], bold=element.style.bold, align=PP_ALIGN.CENTER)
        else:
            family, _ = resolve_font(element.style.font, element.style.bold)
            shape = r._add_text_box(slide, left=rect[0], top=rect[1], width=rect[2], height=rect[3],
                text=element.text, theme=theme, font_name=family, size_pt=element.style.size,
                color_hex=colors[element.color], bold=element.style.bold, fit=False,
                align=PP_ALIGN.CENTER if element.align == "center" else PP_ALIGN.LEFT)
            shape.name = "apex-layout:" + element.key
            tf = shape.text_frame
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.auto_size = MSO_AUTO_SIZE.NONE
        tf.word_wrap = True
        for paragraph in tf.paragraphs:
            paragraph.line_spacing = Pt(element.style.size * element.style.line_spacing)
            paragraph.space_before = Pt(0)
            paragraph.space_after = Inches(element.style.paragraph_gap)
    # Check the actual emitted bounds as well as the preflight plan.
    from .layout_checks import validate_rendered_plan
    validate_rendered_plan(slide, plan)
    r.ppt_trace.trace("LAYOUT", "measured composition", slide=data.get("index"),
                      layout=data.get("layout"), composition=plan.composition,
                      elements=len(plan.elements), diagnostics="; ".join(plan.diagnostics) or "none")
    return plan
