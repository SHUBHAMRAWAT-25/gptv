"""
Central PPT styling loaded from ``pptx_templates/design.json`` (or ``PPT_DESIGN_JSON``).

Applied after slide content is filled so every generated deck shares the same typography
and colors. User-uploaded .pptx templates skip styling unless ``apply_to_user_template``
is true or ``PPT_DESIGN_FORCE=1``.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from typing import Any, Dict, Optional

from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER_TYPE
from pptx.util import Pt


def _hex_to_rgb(value: str) -> RGBColor:
    h = (value or "#000000").lstrip("#").strip()
    if len(h) != 6:
        return RGBColor(0x33, 0x33, 0x33)
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _default_design_path() -> str:
    from apex_backend.libs.paths import pptx_templates_dir

    return str(pptx_templates_dir() / "design.json")


@dataclass
class PptDesign:
    title_font: str
    body_font: str
    title_slide_title_pt: int
    title_slide_subtitle_pt: int
    content_title_pt: int
    content_body_pt: int
    content_bullet_pt: int
    title_color: str
    subtitle_color: str
    body_color: str
    accent_color: str
    content_title_bold: bool
    apply_to_user_template: bool
    #: When False, do not override fonts/colors from design.json — rely on the .pptx master only.
    apply_design_json: bool

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PptDesign":
        return cls(
            title_font=str(d.get("title_font") or "Calibri"),
            body_font=str(d.get("body_font") or "Calibri"),
            title_slide_title_pt=int(d.get("title_slide_title_pt") or 40),
            title_slide_subtitle_pt=int(d.get("title_slide_subtitle_pt") or 22),
            content_title_pt=int(d.get("content_title_pt") or 28),
            content_body_pt=int(d.get("content_body_pt") or 17),
            content_bullet_pt=int(d.get("content_bullet_pt") or 17),
            title_color=str(d.get("title_color") or "#392D7D"),
            subtitle_color=str(d.get("subtitle_color") or "#555555"),
            body_color=str(d.get("body_color") or "#333333"),
            accent_color=str(d.get("accent_color") or "#E86E25"),
            content_title_bold=bool(d.get("content_title_bold", True)),
            apply_to_user_template=bool(d.get("apply_to_user_template", False)),
            apply_design_json=bool(d.get("apply_design_json", True)),
        )


def load_ppt_design() -> PptDesign:
    path = os.environ.get("PPT_DESIGN_JSON") or _default_design_path()
    design = PptDesign.from_dict({})
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                raw = {k: v for k, v in raw.items() if not str(k).startswith("_")}
                design = PptDesign.from_dict(raw)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
    # Optional override (e.g. in llm.env): PPT_APPLY_DESIGN_JSON=0 → template .pptx only
    if os.environ.get("PPT_APPLY_DESIGN_JSON", "").strip().lower() in ("0", "false", "no"):
        design = replace(design, apply_design_json=False)
    return design


def should_apply_design(design: PptDesign, used_user_template: bool) -> bool:
    if not used_user_template:
        return True
    if os.environ.get("PPT_DESIGN_FORCE", "").strip().lower() in ("1", "true", "yes"):
        return True
    return design.apply_to_user_template


def _style_paragraphs(
    text_frame,
    *,
    font_name: str,
    size_pt: int,
    color_hex: str,
    bold_first: bool = False,
) -> None:
    if text_frame is None:
        return
    rgb = _hex_to_rgb(color_hex)
    size = Pt(size_pt)
    for i, p in enumerate(text_frame.paragraphs):
        p.font.name = font_name
        p.font.size = size
        p.font.color.rgb = rgb
        if bold_first and i == 0:
            p.font.bold = True


def style_title_slide(slide, design: PptDesign) -> None:
    for ph in slide.placeholders:
        if not ph.has_text_frame:
            continue
        tf = ph.text_frame
        pht = ph.placeholder_format.type
        if pht == PP_PLACEHOLDER_TYPE.TITLE:
            _style_paragraphs(
                tf,
                font_name=design.title_font,
                size_pt=design.title_slide_title_pt,
                color_hex=design.title_color,
            )
        elif pht == PP_PLACEHOLDER_TYPE.SUBTITLE:
            _style_paragraphs(
                tf,
                font_name=design.body_font,
                size_pt=design.title_slide_subtitle_pt,
                color_hex=design.subtitle_color,
            )


def style_content_slide(slide, design: PptDesign) -> None:
    if slide.shapes.title and slide.shapes.title.has_text_frame:
        _style_paragraphs(
            slide.shapes.title.text_frame,
            font_name=design.title_font,
            size_pt=design.content_title_pt,
            color_hex=design.title_color,
            bold_first=design.content_title_bold,
        )

    for shape in slide.shapes:
        if shape == slide.shapes.title:
            continue
        if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
            tf = shape.text_frame
            for p in tf.paragraphs:
                p.font.name = design.body_font
                p.font.size = Pt(design.content_bullet_pt)
                p.font.color.rgb = _hex_to_rgb(design.body_color)
                p.font.bold = False
