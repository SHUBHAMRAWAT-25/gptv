"""
Theme extraction utility for PowerPoint files.

This module reads a reference PowerPoint file and extracts its visual elements
(colors, fonts, layout) to generate theme configuration that can be applied to
all generated decks.

Usage:
    from apex_ppt.theme_extractor import extract_theme_from_pptx
    
    # Extract theme from a PowerPoint file
    theme = extract_theme_from_pptx("templates/NSE_AIML_Policy_SCOT_Approval_6862.pptx")
    
    # Get the theme as a dictionary for JSON serialization
    theme_dict = theme.to_dict()
    
    # Apply the theme to a deck
    from apex_ppt.renderer import render_deck
    from apex_ppt.state import DeckState
    
    deck = DeckState(theme=theme.name, ...)
    ppt_bytes = render_deck(deck)
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from pptx import Presentation

logger = logging.getLogger(__name__)


@dataclass
class ExtractedTheme:
    """Theme extracted from a PowerPoint file."""
    name: str
    label: str
    
    # Colors
    bg_color: str = "#FFFFFF"
    title_color: str = "#003366"
    subtitle_color: str = "#0066CC"
    body_color: str = "#333333"
    accent_color: str = "#0066CC"
    secondary_accent: str = "#0099CC"
    muted_color: str = "#666666"
    data_palette: Tuple[str, ...] = (
        "#003366", "#0066CC", "#0099CC", "#3399FF", "#66CCFF", "#CCDDFF",
    )
    
    # Fonts
    title_font: str = "Calibri"
    body_font: str = "Calibri"
    mono_font: str = "Consolas"
    
    # Font sizes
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
    
    # Style toggles
    title_bold: bool = True
    dark_mode: bool = False
    use_accent_bar: bool = True
    
    # Source information
    source_file: str = ""
    extracted_at: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "name": self.name,
            "label": self.label,
            "bg_color": self.bg_color,
            "title_color": self.title_color,
            "subtitle_color": self.subtitle_color,
            "body_color": self.body_color,
            "accent_color": self.accent_color,
            "secondary_accent": self.secondary_accent,
            "muted_color": self.muted_color,
            "data_palette": list(self.data_palette),
            "title_font": self.title_font,
            "body_font": self.body_font,
            "mono_font": self.mono_font,
            "title_slide_title_pt": self.title_slide_title_pt,
            "title_slide_subtitle_pt": self.title_slide_subtitle_pt,
            "section_divider_title_pt": self.section_divider_title_pt,
            "action_title_pt": self.action_title_pt,
            "subtitle_pt": self.subtitle_pt,
            "body_pt": self.body_pt,
            "bullet_pt": self.bullet_pt,
            "caption_pt": self.caption_pt,
            "table_header_pt": self.table_header_pt,
            "table_body_pt": self.table_body_pt,
            "stat_number_pt": self.stat_number_pt,
            "title_bold": self.title_bold,
            "dark_mode": self.dark_mode,
            "use_accent_bar": self.use_accent_bar,
            "source_file": self.source_file,
        }
    
    def to_json(self) -> str:
        """Convert to JSON string."""
        return json.dumps(self.to_dict(), indent=2)


def extract_theme_from_pptx(pptx_path: str, *, theme_name: Optional[str] = None) -> ExtractedTheme:
    """
    Extract theme from a PowerPoint file.
    
    Args:
        pptx_path: Path to the PowerPoint file
        theme_name: Optional name for the extracted theme (defaults to filename)
    
    Returns:
        ExtractedTheme with all visual elements
    """
    if not os.path.exists(pptx_path):
        raise FileNotFoundError(f"PowerPoint file not found: {pptx_path}")
    
    # Use filename as theme name if not specified
    if not theme_name:
        theme_name = os.path.splitext(os.path.basename(pptx_path))[0]
    
    # Extract colors, fonts, and layout from the PowerPoint
    prs = Presentation(pptx_path)
    
    # Default theme values
    theme = ExtractedTheme(
        name=theme_name.replace("_", " ").title(),
        label=theme_name.replace("_", " "),
        source_file=pptx_path,
    )
    
    # Extract colors from slide backgrounds and shapes
    colors = _extract_colors(prs)
    if colors:
        theme.bg_color = colors.get("bg_color", theme.bg_color)
        theme.title_color = colors.get("title_color", theme.title_color)
        theme.subtitle_color = colors.get("subtitle_color", theme.subtitle_color)
        theme.body_color = colors.get("body_color", theme.body_color)
        theme.accent_color = colors.get("accent_color", theme.accent_color)
        theme.secondary_accent = colors.get("secondary_accent", theme.secondary_accent)
        theme.muted_color = colors.get("muted_color", theme.muted_color)
        theme.data_palette = tuple(colors.get("data_palette", list(theme.data_palette)))
    
    # Extract fonts from slides
    fonts = _extract_fonts(prs)
    if fonts:
        theme.title_font = fonts.get("title_font", theme.title_font)
        theme.body_font = fonts.get("body_font", theme.body_font)
        theme.mono_font = fonts.get("mono_font", theme.mono_font)
    
    # Extract font sizes
    sizes = _extract_font_sizes(prs)
    if sizes:
        theme.title_slide_title_pt = sizes.get("title_slide_title_pt", theme.title_slide_title_pt)
        theme.title_slide_subtitle_pt = sizes.get("title_slide_subtitle_pt", theme.title_slide_subtitle_pt)
        theme.action_title_pt = sizes.get("action_title_pt", theme.action_title_pt)
        theme.subtitle_pt = sizes.get("subtitle_pt", theme.subtitle_pt)
        theme.body_pt = sizes.get("body_pt", theme.body_pt)
        theme.bullet_pt = sizes.get("bullet_pt", theme.bullet_pt)
    
    # Extract style toggles
    styles = _extract_styles(prs)
    if styles:
        theme.title_bold = styles.get("title_bold", theme.title_bold)
        theme.dark_mode = styles.get("dark_mode", theme.dark_mode)
        theme.use_accent_bar = styles.get("use_accent_bar", theme.use_accent_bar)
    
    return theme


def _extract_colors(prs: Presentation) -> Dict[str, Any]:
    """Extract color palette from PowerPoint slides."""
    colors = {
        "bg_color": "#FFFFFF",
        "title_color": "#003366",
        "subtitle_color": "#0066CC",
        "body_color": "#333333",
        "accent_color": "#0066CC",
        "secondary_accent": "#0099CC",
        "muted_color": "#666666",
        "data_palette": ["#003366", "#0066CC", "#0099CC", "#3399FF", "#66CCFF", "#CCDDFF"],
    }
    
    # Analyze first few slides for color patterns
    slide_count = min(5, len(prs.slides))
    color_counts = {
        "bg": [],
        "title": [],
        "subtitle": [],
        "body": [],
        "accent": [],
    }
    
    for slide in list(prs.slides)[:slide_count]:
        # Check slide background
        try:
            # PowerPoint doesn't expose background color directly in python-pptx
            # We'll infer from shapes
            for shape in slide.shapes:
                if hasattr(shape, "fill") and shape.fill:
                    if hasattr(shape.fill, "fore_color") and hasattr(shape.fill.fore_color, "rgb"):
                        rgb = shape.fill.fore_color.rgb
                        if rgb:
                            hex_color = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
                            # Categorize by position/size
                            if shape.top == 0 and shape.left == 0:
                                color_counts["bg"].append(hex_color)
                            elif shape.height > Inches(1) and shape.width > Inches(2):
                                color_counts["accent"].append(hex_color)
        except Exception:
            pass
        
        # Check text colors
        for shape in slide.shapes:
            if not hasattr(shape, "text_frame") or not shape.text_frame:
                continue
            
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    if not run.font:
                        continue
                    
                    try:
                        if hasattr(run.font, "color") and hasattr(run.font.color, "rgb"):
                            rgb = run.font.color.rgb
                            if rgb:
                                hex_color = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
                                
                                # Categorize by font size
                                if run.font.size and run.font.size.pt:
                                    if run.font.size.pt >= 32:
                                        color_counts["title"].append(hex_color)
                                    elif run.font.size.pt >= 20:
                                        color_counts["subtitle"].append(hex_color)
                                    else:
                                        color_counts["body"].append(hex_color)
                    except Exception:
                        pass
    
    # Determine most common colors
    for category, color_list in color_counts.items():
        if color_list:
            # Find most common color
            from collections import Counter
            counter = Counter(color_list)
            most_common = counter.most_common(1)
            if most_common:
                colors[category + "_color"] = most_common[0][0]
    
    # Update data palette with found colors
    data_colors = []
    for category in ["title", "accent", "secondary", "muted"]:
        color = colors.get(category + "_color")
        if color and color not in data_colors:
            data_colors.append(color)
    
    # Fill remaining palette slots
    default_palette = ["#003366", "#0066CC", "#0099CC", "#3399FF", "#66CCFF", "#CCDDFF"]
    for color in default_palette:
        if len(data_colors) >= 6:
            break
        if color not in data_colors:
            data_colors.append(color)
    
    colors["data_palette"] = data_colors
    
    return colors


def _extract_fonts(prs: Presentation) -> Dict[str, str]:
    """Extract font families from PowerPoint slides."""
    fonts = {
        "title_font": "Calibri",
        "body_font": "Calibri",
        "mono_font": "Consolas",
    }
    
    font_counts = {
        "title": [],
        "body": [],
        "mono": [],
    }
    
    for slide in list(prs.slides)[:5]:
        for shape in slide.shapes:
            if not hasattr(shape, "text_frame") or not shape.text_frame:
                continue
            
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    if not run.font:
                        continue
                    
                    try:
                        font_name = run.font.name
                        if font_name:
                            # Categorize by font size
                            if run.font.size and run.font.size.pt:
                                if run.font.size.pt >= 32:
                                    font_counts["title"].append(font_name)
                                else:
                                    font_counts["body"].append(font_name)
                            else:
                                font_counts["body"].append(font_name)
                    except Exception:
                        pass
    
    # Determine most common fonts
    for category, font_list in font_counts.items():
        if font_list:
            from collections import Counter
            counter = Counter(font_list)
            most_common = counter.most_common(1)
            if most_common:
                fonts[category + "_font"] = most_common[0][0]
    
    return fonts


def _extract_font_sizes(prs: Presentation) -> Dict[str, int]:
    """Extract font sizes from PowerPoint slides."""
    sizes = {
        "title_slide_title_pt": 44,
        "title_slide_subtitle_pt": 22,
        "action_title_pt": 28,
        "subtitle_pt": 16,
        "body_pt": 14,
        "bullet_pt": 14,
        "caption_pt": 10,
        "table_header_pt": 12,
        "table_body_pt": 11,
        "stat_number_pt": 44,
    }
    
    size_counts = {
        "title": [],
        "subtitle": [],
        "body": [],
        "bullet": [],
        "caption": [],
    }
    
    for slide in list(prs.slides)[:5]:
        for shape in slide.shapes:
            if not hasattr(shape, "text_frame") or not shape.text_frame:
                continue
            
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    if not run.font:
                        continue
                    
                    try:
                        if run.font.size and run.font.size.pt:
                            pt = int(run.font.size.pt)
                            
                            # Categorize by font size
                            if pt >= 32:
                                size_counts["title"].append(pt)
                            elif pt >= 20:
                                size_counts["subtitle"].append(pt)
                            elif pt >= 14:
                                size_counts["body"].append(pt)
                            elif pt >= 10:
                                size_counts["bullet"].append(pt)
                            else:
                                size_counts["caption"].append(pt)
                    except Exception:
                        pass
    
    # Determine most common sizes
    for category, size_list in size_counts.items():
        if size_list:
            from collections import Counter
            counter = Counter(size_list)
            most_common = counter.most_common(1)
            if most_common:
                key = category + "_pt"
                if key in sizes:
                    sizes[key] = most_common[0][0]
    
    return sizes


def _extract_styles(prs: Presentation) -> Dict[str, bool]:
    """Extract style toggles from PowerPoint slides."""
    styles = {
        "title_bold": True,
        "dark_mode": False,
        "use_accent_bar": True,
    }
    
    # Check if slides have dark backgrounds
    dark_count = 0
    total_count = 0
    
    for slide in list(prs.slides)[:5]:
        total_count += 1
        try:
            # Check if slide has dark background
            for shape in slide.shapes:
                if hasattr(shape, "fill") and shape.fill:
                    if hasattr(shape.fill, "fore_color") and hasattr(shape.fill.fore_color, "rgb"):
                        rgb = shape.fill.fore_color.rgb
                        if rgb:
                            # Calculate brightness
                            brightness = (rgb[0] * 299 + rgb[1] * 587 + rgb[2] * 114) / 1000
                            if brightness < 100:  # Dark background
                                dark_count += 1
                                break
        except Exception:
            pass
    
    if total_count > 0 and dark_count / total_count > 0.5:
        styles["dark_mode"] = True
    
    return styles


def save_theme_to_json(theme: ExtractedTheme, output_path: str) -> None:
    """Save extracted theme to JSON file."""
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(theme.to_dict(), f, indent=2)
    logger.info(f"Theme saved to {output_path}")


def load_theme_from_json(json_path: str) -> ExtractedTheme:
    """Load theme from JSON file."""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    theme = ExtractedTheme(
        name=data.get("name", "extracted_theme"),
        label=data.get("label", "Extracted Theme"),
        bg_color=data.get("bg_color", "#FFFFFF"),
        title_color=data.get("title_color", "#003366"),
        subtitle_color=data.get("subtitle_color", "#0066CC"),
        body_color=data.get("body_color", "#333333"),
        accent_color=data.get("accent_color", "#0066CC"),
        secondary_accent=data.get("secondary_accent", "#0099CC"),
        muted_color=data.get("muted_color", "#666666"),
        data_palette=tuple(data.get("data_palette", list(theme.data_palette))),
        title_font=data.get("title_font", "Calibri"),
        body_font=data.get("body_font", "Calibri"),
        mono_font=data.get("mono_font", "Consolas"),
        title_slide_title_pt=data.get("title_slide_title_pt", 44),
        title_slide_subtitle_pt=data.get("title_slide_subtitle_pt", 22),
        section_divider_title_pt=data.get("section_divider_title_pt", 40),
        action_title_pt=data.get("action_title_pt", 28),
        subtitle_pt=data.get("subtitle_pt", 16),
        body_pt=data.get("body_pt", 14),
        bullet_pt=data.get("bullet_pt", 14),
        caption_pt=data.get("caption_pt", 10),
        table_header_pt=data.get("table_header_pt", 12),
        table_body_pt=data.get("table_body_pt", 11),
        stat_number_pt=data.get("stat_number_pt", 44),
        title_bold=data.get("title_bold", True),
        dark_mode=data.get("dark_mode", False),
        use_accent_bar=data.get("use_accent_bar", True),
        source_file=data.get("source_file", ""),
    )
    
    return theme


# Helper for Inches conversion
def Inches(value: float) -> Any:
    """Helper for inches conversion in python-pptx."""
    from pptx.util import Inches as PptxInches
    return PptxInches(value)