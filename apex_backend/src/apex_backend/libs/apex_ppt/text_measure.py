"""Font-backed text measurement in inches; never truncates slide content."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

DPI = 144


@dataclass(frozen=True)
class TextStyle:
    font: str = "Calibri"
    size: int = 14
    bold: bool = False
    line_spacing: float = 1.18
    paragraph_gap: float = 0.055


def _font_dirs() -> list:
    """Font folders to search (Windows, macOS incl. Office's bundled fonts, Linux)."""
    dirs = [Path(d) for d in os.environ.get("APEX_PPT_FONT_DIRS", "").split(os.pathsep) if d.strip()]
    dirs += [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
        Path.home() / "Library/Fonts", Path("/Library/Fonts"),
        Path("/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts"),
        Path("/System/Library/Fonts/Supplemental"),
        Path("/usr/share/fonts/truetype/msttcorefonts"), Path("/usr/share/fonts/truetype/crosextra"),
        Path("/usr/share/fonts/truetype/dejavu"), Path("/usr/share/fonts/dejavu"),
        Path.home() / ".fonts",
    ]
    return [d for d in dirs if d.is_dir()]


# Alternative file names used outside Windows (macOS Supplemental fonts).
_ALT_NAMES = {"arial.ttf": ("Arial.ttf",), "arialbd.ttf": ("Arial Bold.ttf",),
              "georgia.ttf": ("Georgia.ttf",), "georgiab.ttf": ("Georgia Bold.ttf",),
              "times.ttf": ("Times New Roman.ttf",), "timesbd.ttf": ("Times New Roman Bold.ttf",)}


@lru_cache(maxsize=64)
def _find_font_file(filename: str):
    wanted = {filename.lower(), *(n.lower() for n in _ALT_NAMES.get(filename.lower(), ()))}
    for directory in _font_dirs():
        try:
            for entry in directory.iterdir():
                if entry.name.lower() in wanted and entry.is_file():
                    return str(entry)
        except OSError:
            continue
    return None


@lru_cache(maxsize=128)
def resolve_font(family: str, bold: bool = False):
    """Return (rendered family, font file). Use the measured fallback in PPT too."""
    directory = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    names = {"calibri": ("calibri.ttf", "calibrib.ttf"), "arial": ("arial.ttf", "arialbd.ttf"),
             "georgia": ("georgia.ttf", "georgiab.ttf"), "segoe ui": ("segoeui.ttf", "segoeuib.ttf"),
             "times new roman": ("times.ttf", "timesbd.ttf")}
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    name, value, _ = winreg.EnumValue(key, i)
                    clean = re.sub(r"\s*\([^)]*\)", "", name).strip().lower()
                    desired = family.lower() + (" bold" if bold else "")
                    if clean == desired:
                        path = directory / value
                        if path.is_file():
                            return family, str(path)
        except OSError:
            pass
    filename = names.get(family.lower(), ("", ""))[int(bold)]
    if filename and (directory / filename).is_file():
        return family, str(directory / filename)
    if (directory / names["arial"][int(bold)]).is_file():
        return "Arial", str(directory / names["arial"][int(bold)])
    # Non-Windows: same files in macOS / Linux font folders.
    found = _find_font_file(filename) if filename else None
    if found:
        return family, found
    found = _find_font_file(names["arial"][int(bold)])
    if found:
        return "Arial", found
    # Pillow ships/resolves this font on many Linux distributions.
    for path in ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            ImageFont.truetype(path, 28)
            return "DejaVu Sans", path
        except OSError:
            pass
    raise RuntimeError("No measurable TrueType font found. Install Arial or DejaVu Sans.")


@lru_cache(maxsize=512)
def _font(style: TextStyle):
    _, path = resolve_font(style.font, style.bold)
    return ImageFont.truetype(path, round(style.size * DPI / 72))


def wrap_lines(text: str, width: float, style: TextStyle) -> list[str]:
    """Wrap words and long tokens using actual glyph advances, preserving paragraphs."""
    if width <= 0:
        raise ValueError("Text width must be positive")
    font = _font(style)
    # Conservative allowance for differences in Office/viewer glyph rendering.
    limit = width * DPI / 1.04
    lines = []
    for paragraph in str(text or "").split("\n"):
        current = ""
        for word in paragraph.split():
            candidate = (current + " " + word).strip()
            if font.getlength(candidate) <= limit:
                current = candidate
                continue
            if current:
                lines.append(current)
                current = ""
            for character in word:
                if current and font.getlength(current + character) > limit:
                    lines.append(current)
                    current = ""
                current += character
        lines.append(current)
    return lines


def text_height(text: str, width: float, style: TextStyle) -> float:
    return _text_height(str(text or ""), round(width, 6), style)


@lru_cache(maxsize=2048)
def _text_height(text: str, width: float, style: TextStyle) -> float:
    if not str(text or "").strip():
        return 0.0
    count = len(wrap_lines(text, width, style))
    paragraphs = str(text).count("\n")
    return count * style.size / 72 * style.line_spacing + paragraphs * style.paragraph_gap + 0.065
