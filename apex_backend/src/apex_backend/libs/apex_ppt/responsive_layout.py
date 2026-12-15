"""
Responsive layout engine for PowerPoint slides.

This module provides:
- Available space calculation for text boxes
- AutoFit functionality that adjusts font size based on content
- Bullet point limiting (max 5-6 per slide)
- Font size reduction within readable range (18-24 pt)
- Continuation slide generation when content exceeds layout capacity
- Text overflow validation before saving
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
from dataclasses import asdict, dataclass, field

from pptx.util import Emu, Inches, Pt
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

from . import renderer
from .themes import Theme
from .schemas import LAYOUT_SPECS, validate_slide, word_count_of_slide


# ── 16:9 Standard Canvas Dimensions (13.333" x 7.5") ─────────────────────────
CANVAS_WIDTH = Inches(13.333)
CANVAS_HEIGHT = Inches(7.5)
MARGIN_LEFT = Inches(0.5)
MARGIN_RIGHT = Inches(0.5)
MARGIN_TOP = Inches(0.5)
MARGIN_BOTTOM = Inches(0.3)
MIN_ELEMENT_GAP = Inches(0.35)


@dataclass
class BoundingBox:
    """Bounding box for geometric layout and collision detection."""
    name: str
    left: float
    top: float
    width: float
    height: float
    shape_type: str = "shape"
    region: str = ""
    z_index: int = 0
    minimum_gap: float = Inches(0.2)
    source_id: str = ""
    is_background: bool = False
    font_size_pt: Optional[int] = None

    @property
    def right(self) -> float:
        return self.left + self.width

    @property
    def bottom(self) -> float:
        return self.top + self.height

    def intersects(self, other: BoundingBox, margin: float = 0.0) -> bool:
        """True if this box overlaps other box by more than margin."""
        if self.is_background or other.is_background:
            return False
        return not (
            self.right <= other.left + margin or
            self.left >= other.right - margin or
            self.bottom <= other.top + margin or
            self.top >= other.bottom - margin
        )

    def overlap_area(self, other: BoundingBox) -> float:
        """Calculate the intersection area with another box in EMU^2 / sq-units."""
        if self.is_background or other.is_background:
            return 0.0
        x_overlap = max(0.0, min(self.right, other.right) - max(self.left, other.left))
        y_overlap = max(0.0, min(self.bottom, other.bottom) - max(self.top, other.top))
        return x_overlap * y_overlap


@dataclass
class GeometricViolation:
    """A detected geometric overlap, clipping, or readability error."""
    rule: str
    shape_a: str
    shape_b: str = ""
    severity: str = "error"
    action: str = ""
    details: str = ""
    overlap_area: float = 0.0
    recommended_action: str = ""

    def __post_init__(self):
        if not self.recommended_action and self.action:
            self.recommended_action = self.action
        elif not self.action and self.recommended_action:
            self.action = self.recommended_action

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TextMeasurementResult:
    """Real geometric text measurement result for capacity validation."""
    available_width: float
    available_height: float
    estimated_line_count: int
    estimated_text_height: float
    max_safe_characters: int
    max_safe_words: int
    max_safe_lines: int
    overflow_status: bool
    recommended_action: str
    details: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_overflowing(self) -> bool:
        return self.overflow_status

    @property
    def overflow_ratio(self) -> float:
        if self.available_height <= 0:
            return 1.0
        return self.estimated_text_height / self.available_height

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def measure_text_capacity(
    text: str,
    box_width: float = 0.0,
    box_height: float = 0.0,
    *,
    width_in: Optional[float] = None,
    height_in: Optional[float] = None,
    font_name: str = "Calibri",
    font_size_pt: int = 16,
    is_bold: bool = False,
    line_spacing: float = 1.25,
    padding_x: float = Inches(0.1),
    padding_y: float = Inches(0.1),
    bullet_indent: bool = False,
) -> TextMeasurementResult:
    """Calculate dynamic text capacity from font metrics and container dimensions."""
    bw = Inches(width_in) if width_in is not None else (Inches(box_width) if 0 < box_width < 100 else box_width)
    bh = Inches(height_in) if height_in is not None else (Inches(box_height) if 0 < box_height < 100 else box_height)

    avail_w = max(Inches(0.1), bw - 2 * padding_x)
    if bullet_indent:
        avail_w = max(Inches(0.1), avail_w - Inches(0.25))
    avail_h = max(Inches(0.1), bh - 2 * padding_y)

    char_ratio = 0.50
    f_lower = font_name.lower()
    if "arial" in f_lower:
        char_ratio = 0.53
    elif "times" in f_lower or "georgia" in f_lower:
        char_ratio = 0.48
    if is_bold:
        char_ratio *= 1.15

    base_char_w = (font_size_pt / 72.0) * Inches(1.0) * char_ratio
    line_h = (font_size_pt / 72.0) * Inches(1.0) * line_spacing

    paragraphs = (text or "").split("\n")
    total_lines = 0

    for p in paragraphs:
        p = p.strip()
        if not p:
            total_lines += 1
            continue
        words = p.split()
        cur_line_w = 0.0
        p_lines = 1
        for w in words:
            w_len = 0.0
            for ch in w:
                if ch.isupper():
                    w_len += base_char_w * 1.28
                elif ch.isdigit():
                    w_len += base_char_w * 1.12
                elif ch in ".,;:!?'\"()-":
                    w_len += base_char_w * 0.45
                elif ch in "@#$%&*+=":
                    w_len += base_char_w * 1.10
                else:
                    w_len += base_char_w

            space_w = base_char_w * 0.40
            if cur_line_w + (space_w if cur_line_w > 0 else 0) + w_len <= avail_w:
                cur_line_w += (space_w if cur_line_w > 0 else 0) + w_len
            else:
                p_lines += 1
                cur_line_w = w_len
        total_lines += p_lines

    est_height = total_lines * line_h
    max_safe_lines = max(1, int(avail_h / line_h))
    chars_per_line = max(10, int(avail_w / base_char_w))
    max_safe_chars = max_safe_lines * chars_per_line
    max_safe_words = max(5, int(max_safe_chars / 5.5))

    overflow = est_height > avail_h
    action = "none"
    if overflow:
        if total_lines > max_safe_lines * 1.5:
            action = "split_slide"
        else:
            action = "compress_text"

    return TextMeasurementResult(
        available_width=avail_w,
        available_height=avail_h,
        estimated_line_count=total_lines,
        estimated_text_height=est_height,
        max_safe_characters=max_safe_chars,
        max_safe_words=max_safe_words,
        max_safe_lines=max_safe_lines,
        overflow_status=overflow,
        recommended_action=action,
        details={
            "font_name": font_name,
            "font_size_pt": font_size_pt,
            "line_height": line_h,
            "total_paragraphs": len(paragraphs),
        }
    )


class SlideCanvas:
    """Fixed-region layout canvas for 16:9 widescreen slides.
    
    Coordinates named regions, calculates relative positions, and detects
    shape-to-shape collisions.
    """
    def __init__(
        self,
        width: float = CANVAS_WIDTH,
        height: float = CANVAS_HEIGHT,
        margin_left: float = MARGIN_LEFT,
        margin_right: float = MARGIN_RIGHT,
        margin_top: float = MARGIN_TOP,
        margin_bottom: float = MARGIN_BOTTOM,
        min_gap: float = MIN_ELEMENT_GAP,
    ):
        self.width = width
        self.height = height
        self.margin_left = margin_left
        self.margin_right = margin_right
        self.margin_top = margin_top
        self.margin_bottom = margin_bottom
        self.min_gap = min_gap
        self.shapes: List[BoundingBox] = []

    def available_width(self) -> float:
        return self.width - (self.margin_left + self.margin_right)

    def available_height(self) -> float:
        return self.height - (self.margin_top + self.margin_bottom)

    def header_region(self) -> Tuple[float, float, float, float]:
        """Header region: (left, top, width, height)"""
        return self.margin_left, self.margin_top, self.available_width(), Inches(1.1)

    def body_region(self) -> Tuple[float, float, float, float]:
        """Main body region: (left, top, width, height)"""
        top = Inches(1.8)
        bottom = self.height - Inches(0.8)
        return self.margin_left, top, self.available_width(), bottom - top

    def footer_region(self) -> Tuple[float, float, float, float]:
        """Footer region: (left, top, width, height)"""
        top = self.height - Inches(0.6)
        return self.margin_left, top, self.available_width(), Inches(0.4)

    def split_columns(self, count: int, gap: Optional[float] = None) -> List[Tuple[float, float, float, float]]:
        """Calculate non-overlapping columns in the body region."""
        bx, by, bw, bh = self.body_region()
        g = gap if gap is not None else self.min_gap
        total_gaps = g * (count - 1)
        col_w = (bw - total_gaps) / max(1, count)
        cols = []
        for i in range(count):
            col_x = bx + i * (col_w + g)
            cols.append((col_x, by, col_w, bh))
        return cols

    def below(self, box: BoundingBox, gap: Optional[float] = None) -> float:
        """Y coordinate immediately below a given box."""
        g = gap if gap is not None else self.min_gap
        return box.bottom + g

    def right_of(self, box: BoundingBox, gap: Optional[float] = None) -> float:
        """X coordinate immediately right of a given box."""
        g = gap if gap is not None else self.min_gap
        return box.right + g

    def register_shape(
        self,
        name: str,
        left: float,
        top: float,
        width: float,
        height: float,
        shape_type: str = "shape",
        region: str = "",
        z_index: int = 0,
        minimum_gap: float = Inches(0.2),
        source_id: str = "",
        is_background: bool = False,
        font_size_pt: Optional[int] = None,
    ) -> BoundingBox:
        box = BoundingBox(
            name=name,
            left=left,
            top=top,
            width=width,
            height=height,
            shape_type=shape_type,
            region=region,
            z_index=z_index,
            minimum_gap=minimum_gap,
            source_id=source_id,
            is_background=is_background,
            font_size_pt=font_size_pt,
        )
        self.shapes.append(box)
        return box

    def check_collisions(self) -> List[GeometricViolation]:
        """Detect boundary clipping, shape collisions, and font violations."""
        violations: List[GeometricViolation] = []
        for s in self.shapes:
            if s.is_background:
                continue
            if s.left < self.margin_left - Inches(0.05):
                violations.append(GeometricViolation(
                    rule="slide_boundary_clipping",
                    shape_a=s.name,
                    severity="error",
                    action="shift_right",
                    recommended_action="shift_right",
                    details=f"Shape '{s.name}' extends left past margin"
                ))
            if s.right > self.width - self.margin_right + Inches(0.05):
                violations.append(GeometricViolation(
                    rule="slide_boundary_clipping",
                    shape_a=s.name,
                    severity="error",
                    action="shrink_width",
                    recommended_action="shrink_width",
                    details=f"Shape '{s.name}' extends right past margin"
                ))
            if s.shape_type == "footer":
                if s.bottom > self.height + Inches(0.05):
                    violations.append(GeometricViolation(
                        rule="slide_boundary_clipping",
                        shape_a=s.name,
                        severity="error",
                        action="shrink_height",
                        recommended_action="shrink_height",
                        details=f"Footer shape '{s.name}' overflows slide bottom"
                    ))
                continue
            if s.bottom > self.height - self.margin_bottom + Inches(0.05):
                violations.append(GeometricViolation(
                    rule="slide_boundary_clipping",
                    shape_a=s.name,
                    severity="error",
                    action="shrink_height",
                    recommended_action="shrink_height",
                    details=f"Shape '{s.name}' overflows bottom safe area"
                ))
            if s.font_size_pt is not None and s.font_size_pt < 14 and s.shape_type not in ("badge", "kicker", "caption", "footer"):
                violations.append(GeometricViolation(
                    rule="font_size_too_small",
                    shape_a=s.name,
                    severity="warning",
                    action="increase_font",
                    recommended_action="increase_font",
                    details=f"Shape '{s.name}' font size {s.font_size_pt}pt is below minimum readable 14-16pt"
                ))

        n = len(self.shapes)
        for i in range(n):
            for j in range(i + 1, n):
                a, b = self.shapes[i], self.shapes[j]
                if a.is_background or b.is_background:
                    continue
                if a.intersects(b, margin=Inches(0.02)):
                    area = a.overlap_area(b)
                    violations.append(GeometricViolation(
                        rule="shape_overlap",
                        shape_a=a.name,
                        shape_b=b.name,
                        severity="error",
                        action="reduce_card_width_or_switch_layout",
                        recommended_action="reduce_card_width_or_switch_layout",
                        overlap_area=area,
                        details=f"Collision detected between '{a.name}' and '{b.name}' (overlap area: {area:.1f})"
                    ))
        return violations


# ── Constants for responsive layout ───────────────────────────────────────────

# Readable font size range
MIN_FONT_SIZE_PT = 18
MAX_FONT_SIZE_PT = 24

# Maximum bullet points per slide
MAX_BULLETS_PER_SLIDE = 6

# Maximum content height as percentage of available space
MAX_CONTENT_HEIGHT_PCT = 0.85

# Padding for text boxes
TEXT_PADDING_X = Inches(0.1)
TEXT_PADDING_Y = Inches(0.05)

# Continuation slide indicator
CONTINUATION_PREFIX = "(Continued)"


@dataclass
class TextFitResult:
    """Result of fitting text into available space."""
    fits: bool
    font_size_pt: int
    wrapped_lines: List[str]
    overflow_text: str = ""
    adjusted_content: str = ""


@dataclass
class SlideSpace:
    """Available space on a slide for content."""
    left: float
    top: float
    width: float
    height: float
    # Available height after accounting for title bar
    content_top: float
    content_bottom: float
    content_height: float


# ── Space calculation helpers ────────────────────────────────────────────────


def calculate_slide_space(slide_width: float, slide_height: float) -> SlideSpace:
    """Calculate available space on a slide for content.
    
    Args:
        slide_width: Total slide width in EMU
        slide_height: Total slide height in EMU
        
    Returns:
        SlideSpace with available dimensions
    """
    # Use renderer constants
    margin_x = renderer.MARGIN_X
    margin_top = renderer.MARGIN_TOP
    title_height = renderer.TITLE_HEIGHT
    content_top = renderer.CONTENT_TOP
    content_bottom = renderer.CONTENT_BOTTOM
    
    return SlideSpace(
        left=margin_x,
        top=margin_top,
        width=slide_width - 2 * margin_x,
        height=slide_height - 2 * margin_top,
        content_top=content_top,
        content_bottom=content_bottom,
        content_height=content_bottom - content_top,
    )


def calculate_text_box_space(
    slide_space: SlideSpace,
    title_height: float = Inches(0.9),
    padding_y: float = TEXT_PADDING_Y
) -> Tuple[float, float, float, float]:
    """Calculate available space for a text box.
    
    Returns:
        Tuple of (left, top, width, height) in EMU
    """
    left = slide_space.left
    top = slide_space.content_top
    width = slide_space.width
    height = slide_space.content_height - title_height
    
    return left, top, width, height


# ── Text fitting logic ───────────────────────────────────────────────────────


def _estimate_lines(text: str, font_size_pt: int, max_width: float) -> int:
    """Estimate number of lines text will occupy.
    
    Args:
        text: Text to measure
        font_size_pt: Font size in points
        max_width: Maximum width in EMU
        
    Returns:
        Estimated number of lines
    """
    # Average character width is roughly 0.5 * font_size in points
    # Convert to EMU (1 point = 12700 EMU)
    chars_per_line = max(1, int(max_width / (font_size_pt * 12700 * 0.5)))
    
    lines = 1
    current_line_len = 0
    
    for word in text.split():
        if current_line_len + len(word) + 1 <= chars_per_line:
            current_line_len += len(word) + 1
        else:
            lines += 1
            current_line_len = len(word)
    
    return lines


def _estimate_text_height(text: str, font_size_pt: int, max_width: float) -> float:
    """Estimate height of text in EMU.
    
    Args:
        text: Text to measure
        font_size_pt: Font size in points
        max_width: Maximum width in EMU
        
    Returns:
        Estimated height in EMU
    """
    lines = _estimate_lines(text, font_size_pt, max_width)
    # Line height is typically 1.2x font size
    line_height_emu = font_size_pt * 12700 * 1.2
    return lines * line_height_emu + TEXT_PADDING_Y * 2


def fit_text(
    text: str,
    available_width: float,
    available_height: float,
    min_size: int = MIN_FONT_SIZE_PT,
    max_size: int = MAX_FONT_SIZE_PT,
    font_name: str = "Calibri"
) -> TextFitResult:
    """Find the largest font size that fits text in available space.
    
    Args:
        text: Text to fit
        available_width: Available width in EMU
        available_height: Available height in EMU
        min_size: Minimum font size in points
        max_size: Maximum font size in points
        font_name: Font family name
        
    Returns:
        TextFitResult with fitting information
    """
    if not text or not text.strip():
        return TextFitResult(
            fits=True,
            font_size_pt=max_size,
            wrapped_lines=[],
            overflow_text="",
            adjusted_content=""
        )
    
    # Try font sizes from max to min
    for font_size in range(max_size, min_size - 1, -1):
        estimated_height = _estimate_text_height(text, font_size, available_width)
        
        if estimated_height <= available_height:
            # Calculate wrapped lines
            wrapped_lines = _wrap_text(text, available_width, font_size)
            return TextFitResult(
                fits=True,
                font_size_pt=font_size,
                wrapped_lines=wrapped_lines,
                overflow_text="",
                adjusted_content="\n".join(wrapped_lines)
            )
    
    # If nothing fits, use minimum size and show overflow
    wrapped_lines = _wrap_text(text, available_width, min_size)
    overflow_lines = _estimate_lines(text, min_size, available_width) - len(wrapped_lines)
    
    return TextFitResult(
        fits=False,
        font_size_pt=min_size,
        wrapped_lines=wrapped_lines,
        overflow_text=f"... ({overflow_lines} lines truncated)",
        adjusted_content="\n".join(wrapped_lines)
    )


def _wrap_text(text: str, max_width: float, font_size_pt: int) -> List[str]:
    """Wrap text to fit within max width.
    
    Args:
        text: Text to wrap
        max_width: Maximum width in EMU
        font_size_pt: Font size in points
        
    Returns:
        List of wrapped lines
    """
    if not text:
        return []
    
    # Calculate characters per line
    chars_per_line = max(1, int(max_width / (font_size_pt * 12700 * 0.5)))
    
    words = text.split()
    lines = []
    current_line = []
    current_length = 0
    
    for word in words:
        word_length = len(word) + 1  # +1 for space
        
        if current_length + word_length <= chars_per_line:
            current_line.append(word)
            current_length += word_length
        else:
            if current_line:
                lines.append(" ".join(current_line))
            current_line = [word]
            current_length = word_length
    
    if current_line:
        lines.append(" ".join(current_line))
    
    return lines


# ── Content splitting for continuation slides ────────────────────────────────


def split_content_for_continuation(
    content: List[str],
    max_items: int = MAX_BULLETS_PER_SLIDE,
    continuation_prefix: str = CONTINUATION_PREFIX
) -> List[Tuple[List[str], bool]]:
    """Split content into chunks that fit on slides, with continuation indicators.
    
    Args:
        content: List of content items (bullets, cards, etc.)
        max_items: Maximum items per slide
        continuation_prefix: Prefix for continuation slides
        
    Returns:
        List of (items, is_continuation) tuples
    """
    if not content:
        return []
    
    result = []
    remaining = content.copy()
    is_first = True
    
    while remaining:
        chunk = remaining[:max_items]
        is_continuation = not is_first
        result.append((chunk, is_continuation))
        
        remaining = remaining[max_items:]
        is_first = False
    
    return result


def split_bullets_for_continuation(
    bullets: List[str],
    max_bullets: int = MAX_BULLETS_PER_SLIDE
) -> List[Dict[str, Any]]:
    """Split bullets into multiple slide content dicts with continuation handling.
    
    Args:
        bullets: List of bullet strings
        max_bullets: Maximum bullets per slide
        
    Returns:
        List of slide content dicts
    """
    if not bullets:
        return []
    
    result = []
    remaining = bullets.copy()
    slide_num = 1
    
    while remaining:
        chunk = remaining[:max_bullets]
        is_continuation = slide_num > 1
        
        slide_content = {
            "bullets": chunk,
            "action_title": f"{CONTINUATION_PREFIX} {slide_num}" if is_continuation else "Key Points",
        }
        
        result.append(slide_content)
        remaining = remaining[max_bullets:]
        slide_num += 1
    
    return result


def split_cards_for_continuation(
    cards: List[Dict[str, Any]],
    max_cards: int = 6
) -> List[Dict[str, Any]]:
    """Split cards into multiple slide content dicts with continuation handling.
    
    Args:
        cards: List of card dicts
        max_cards: Maximum cards per slide
        
    Returns:
        List of slide content dicts
    """
    if not cards:
        return []
    
    result = []
    remaining = cards.copy()
    slide_num = 1
    
    while remaining:
        chunk = remaining[:max_cards]
        is_continuation = slide_num > 1
        
        slide_content = {
            "cards": chunk,
            "action_title": f"{CONTINUATION_PREFIX} {slide_num}" if is_continuation else "Key Insights",
        }
        
        result.append(slide_content)
        remaining = remaining[max_cards:]
        slide_num += 1
    
    return result


# ── Validation helpers ───────────────────────────────────────────────────────


def validate_text_overflow(
    text: str,
    font_size_pt: int,
    max_width: float,
    max_height: float
) -> Tuple[bool, str]:
    """Validate that text fits within specified dimensions.
    
    Args:
        text: Text to validate
        font_size_pt: Font size in points
        max_width: Maximum width in EMU
        max_height: Maximum height in EMU
        
    Returns:
        Tuple of (fits, message)
    """
    if not text or not text.strip():
        return True, "No text to validate"
    
    estimated_height = _estimate_text_height(text, font_size_pt, max_width)
    
    if estimated_height > max_height:
        overflow_pct = (estimated_height - max_height) / max_height * 100
        return False, f"Text overflows by {overflow_pct:.1f}% (estimated: {estimated_height/12700:.2f}in, available: {max_height/12700:.2f}in)"
    
    return True, "Text fits within available space"


def validate_slide_content(
    slide_data: Dict[str, Any],
    layout: str,
    theme: Theme
) -> List[str]:
    """Validate that slide content fits within layout constraints.
    
    Args:
        slide_data: Slide content dict
        layout: Layout type
        theme: Theme to use for sizing
        
    Returns:
        List of validation warnings (empty if valid)
    """
    warnings = []
    
    # Check bullet count
    bullets = slide_data.get("bullets", [])
    if isinstance(bullets, list) and len(bullets) > MAX_BULLETS_PER_SLIDE:
        warnings.append(
            f"Too many bullets ({len(bullets)} > {MAX_BULLETS_PER_SLIDE}). "
            f"Consider creating a continuation slide."
        )
    
    # Check card count for card-based layouts
    if layout in ("executive_summary", "three_column_cards", "stat_cards"):
        cards = slide_data.get("cards", [])
        if isinstance(cards, list) and len(cards) > MAX_BULLETS_PER_SLIDE:
            warnings.append(
                f"Too many cards ({len(cards)} > {MAX_BULLETS_PER_SLIDE}). "
                f"Consider creating a continuation slide."
            )
    
    # Check word count for body text
    body_text = slide_data.get("body_text", "")
    if body_text:
        wc = word_count_of_slide(slide_data)
        spec = LAYOUT_SPECS.get(layout, {})
        min_wc = spec.get("min_word_count", 0)
        
        if wc < min_wc:
            warnings.append(
                f"Low content depth ({wc} words < {min_wc} minimum). "
                f"Consider adding more detail or splitting content."
            )
    
    return warnings


# ── Content adjustment helpers ───────────────────────────────────────────────


def adjust_font_size_for_fit(
    text: str,
    available_width: float,
    available_height: float,
    theme: Theme,
    layout: str
) -> int:
    """Determine the appropriate font size for text to fit in available space.
    
    Args:
        text: Text to fit
        available_width: Available width in EMU
        available_height: Available height in EMU
        theme: Theme to use for sizing
        layout: Layout type
        
    Returns:
        Adjusted font size in points
    """
    # Get base font size from theme
    if layout == "title_bullets":
        base_size = theme.bullet_pt
    elif layout == "executive_summary":
        base_size = theme.body_pt
    else:
        base_size = theme.body_pt
    
    # Try to fit within constraints
    result = fit_text(
        text,
        available_width,
        available_height,
        min_size=MIN_FONT_SIZE_PT,
        max_size=MAX_FONT_SIZE_PT
    )
    
    return result.font_size_pt


def reduce_bullets_if_needed(
    bullets: List[str],
    max_bullets: int = MAX_BULLETS_PER_SLIDE
) -> Tuple[List[str], List[str]]:
    """Reduce bullet list if it exceeds maximum, returning both lists.
    
    Args:
        bullets: Original bullet list
        max_bullets: Maximum allowed bullets
        
    Returns:
        Tuple of (reduced_bullets, removed_bullets)
    """
    if len(bullets) <= max_bullets:
        return bullets, []
    
    reduced = bullets[:max_bullets]
    removed = bullets[max_bullets:]
    
    return reduced, removed


def merge_small_bullets(
    bullets: List[str],
    max_bullets: int = MAX_BULLETS_PER_SLIDE,
    min_words_per_bullet: int = 10
) -> List[str]:
    """Merge small bullets to fit within maximum count.
    
    Args:
        bullets: Original bullet list
        max_bullets: Maximum allowed bullets
        min_words_per_bullet: Minimum words per merged bullet
        
    Returns:
        Merged bullet list
    """
    if len(bullets) <= max_bullets:
        return bullets
    
    # Calculate how many bullets to merge
    to_remove = len(bullets) - max_bullets
    
    # Merge from the end
    result = bullets[:-to_remove] if to_remove < len(bullets) else bullets[:1]
    
    if to_remove > 0 and to_remove < len(bullets):
        merged = " ".join(bullets[-to_remove:])
        result.append(merged)
    
    return result


# ── Continuation slide generation ────────────────────────────────────────────


def generate_continuation_slides(
    original_slide: Dict[str, Any],
    content_key: str,
    max_items: int = MAX_BULLETS_PER_SLIDE
) -> List[Dict[str, Any]]:
    """Generate continuation slides for content that exceeds capacity.
    
    Args:
        original_slide: Original slide content
        content_key: Key containing content to split (e.g., 'bullets', 'cards')
        max_items: Maximum items per slide
        
    Returns:
        List of continuation slide content dicts
    """
    content = original_slide.get(content_key, [])
    
    if not content or len(content) <= max_items:
        return []
    
    continuation_slides = []
    remaining = content.copy()
    slide_num = 1
    
    while len(remaining) > max_items:
        chunk = remaining[:max_items]
        remaining = remaining[max_items:]
        slide_num += 1
        
        continuation = original_slide.copy()
        continuation[content_key] = chunk
        continuation["action_title"] = f"{CONTINUATION_PREFIX} {slide_num}"
        
        # Remove speaker notes from continuation slides to avoid repetition
        if "speaker_notes" in continuation:
            continuation["speaker_notes"] = f"See previous slide for context. {CONTINUATION_PREFIX} {slide_num}."
        
        continuation_slides.append(continuation)
    
    # Handle remaining items
    if remaining:
        continuation = original_slide.copy()
        continuation[content_key] = remaining
        continuation["action_title"] = f"{CONTINUATION_PREFIX} {slide_num + 1}"
        
        if "speaker_notes" in continuation:
            continuation["speaker_notes"] = f"See previous slides for context. Final continuation slide."
        
        continuation_slides.append(continuation)
    
    return continuation_slides


def generate_continuation_for_bullets(
    original_slide: Dict[str, Any],
    max_bullets: int = MAX_BULLETS_PER_SLIDE
) -> List[Dict[str, Any]]:
    """Generate continuation slides specifically for bullet lists.
    
    Args:
        original_slide: Original slide content
        max_bullets: Maximum bullets per slide
        
    Returns:
        List of continuation slide content dicts
    """
    return generate_continuation_slides(
        original_slide,
        "bullets",
        max_bullets
    )


def generate_continuation_for_cards(
    original_slide: Dict[str, Any],
    max_cards: int = 6
) -> List[Dict[str, Any]]:
    """Generate continuation slides specifically for card lists.
    
    Args:
        original_slide: Original slide content
        max_cards: Maximum cards per slide
        
    Returns:
        List of continuation slide content dicts
    """
    return generate_continuation_slides(
        original_slide,
        "cards",
        max_cards
    )


# ── Integration with renderer ────────────────────────────────────────────────


def render_with_responsive_layout(
    slide,
    data: Dict[str, Any],
    theme: Theme,
    deck: Any,
    layout: str
) -> None:
    """Render a slide with responsive layout calculations.
    
    This function wraps the standard renderer with:
    - Space calculation before rendering
    - AutoFit font size adjustment
    - Continuation slide generation for overflow content
    
    Args:
        slide: PowerPoint slide object
        data: Slide content dict
        theme: Theme to use
        deck: Deck state
        layout: Layout type
    """
    # Calculate available space
    slide_space = calculate_slide_space(
        slide.slide_width if hasattr(slide, 'slide_width') else renderer.SLIDE_W,
        slide.slide_height if hasattr(slide, 'slide_height') else renderer.SLIDE_H
    )
    
    # Check for content that needs continuation
    bullets = data.get("bullets", [])
    cards = data.get("cards", [])
    
    # Generate continuation slides if needed
    continuation_slides = []
    
    if isinstance(bullets, list) and len(bullets) > MAX_BULLETS_PER_SLIDE:
        continuation_slides = generate_continuation_for_bullets(data)
        # Reduce bullets for current slide
        data = data.copy()
        data["bullets"] = bullets[:MAX_BULLETS_PER_SLIDE]
    
    elif isinstance(cards, list) and len(cards) > MAX_BULLETS_PER_SLIDE:
        continuation_slides = generate_continuation_for_cards(data)
        # Reduce cards for current slide
        data = data.copy()
        data["cards"] = cards[:MAX_BULLETS_PER_SLIDE]
    
    # Render the main slide
    from . import renderer as rend
    renderer_func = rend.RENDERERS.get(layout, rend.RENDERERS["title_bullets"])
    renderer_func(slide, data, theme, deck)
    
    # Return continuation slides for later rendering
    # Note: This would need to be integrated into the main render_deck function
    return continuation_slides