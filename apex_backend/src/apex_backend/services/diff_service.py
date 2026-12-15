"""Text difference service for VSCode/Git-style side-by-side comparison.

This module provides industrial-level text comparison using Python's built-in
difflib module for line-level and character-level diff computation.
"""

import re
from typing import List, Dict, Any, Optional
from difflib import SequenceMatcher

from apex_backend.core.logging.structured_logging import get_logger

logger = get_logger("apex.diff_service")


# Maximum input size to prevent DoS attacks
MAX_INPUT_SIZE = 1000000  # 1MB
MAX_LINES = 10000  # Maximum lines per file


class DiffSegment:
    """Represents a single character-level segment in a modified line."""
    
    def __init__(self, text: str, status: str):
        """
        Args:
            text: The text content of this segment
            status: One of 'equal', 'insert', 'delete', 'replace'
        """
        self.text = text
        self.status = status


class DiffLine:
    """Represents a single line in the diff output."""
    
    def __init__(
        self,
        line_type: str,
        original_text: Optional[str] = None,
        original_line_num: Optional[int] = None,
        changed_text: Optional[str] = None,
        changed_line_num: Optional[int] = None,
        original_segments: Optional[List[DiffSegment]] = None,
        changed_segments: Optional[List[DiffSegment]] = None,
    ):
        """
        Args:
            line_type: One of 'unchanged', 'added', 'removed', 'modified'
            original_text: Text from original file (None for added lines)
            original_line_num: Line number in original file (None for added lines)
            changed_text: Text from changed file (None for removed lines)
            changed_line_num: Line number in changed file (None for removed lines)
            original_segments: Character-level segments for original line
            changed_segments: Character-level segments for changed line
        """
        self.line_type = line_type
        self.original_text = original_text
        self.original_line_num = original_line_num
        self.changed_text = changed_text
        self.changed_line_num = changed_line_num
        self.original_segments = original_segments or []
        self.changed_segments = changed_segments or []


class DiffStatistics:
    """Statistics about the diff result."""
    
    def __init__(
        self,
        total_original: int,
        total_changed: int,
        added: int,
        removed: int,
        modified: int,
        unchanged: int,
    ):
        """
        Args:
            total_original: Total lines in original file
            total_changed: Total lines in changed file
            added: Number of added lines
            removed: Number of removed lines
            modified: Number of modified lines
            unchanged: Number of unchanged lines
        """
        self.total_original = total_original
        self.total_changed = total_changed
        self.added = added
        self.removed = removed
        self.modified = modified
        self.unchanged = unchanged
    
    def to_dict(self) -> Dict[str, int]:
        """Convert statistics to dictionary."""
        return {
            "total_original": self.total_original,
            "total_changed": self.total_changed,
            "added": self.added,
            "removed": self.removed,
            "modified": self.modified,
            "unchanged": self.unchanged,
        }


class DiffResult:
    """Complete diff result with lines and statistics."""
    
    def __init__(self, lines: List[DiffLine], statistics: DiffStatistics):
        """
        Args:
            lines: List of DiffLine objects representing the diff
            statistics: DiffStatistics object with summary stats
        """
        self.lines = lines
        self.statistics = statistics
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert diff result to dictionary for JSON response."""
        return {
            "lines": [self._line_to_dict(line) for line in self.lines],
            "statistics": self.statistics.to_dict(),
        }
    
    def _line_to_dict(self, line: DiffLine) -> Dict[str, Any]:
        """Convert a single DiffLine to dictionary."""
        result = {"line_type": line.line_type}
        
        if line.original_text is not None:
            result["original_text"] = line.original_text
            result["original_line_num"] = line.original_line_num
            if line.original_segments:
                result["original_segments"] = [
                    {"text": seg.text, "status": "unchanged" if seg.status == "equal" else seg.status}
                    for seg in line.original_segments
                ]
        
        if line.changed_text is not None:
            result["changed_text"] = line.changed_text
            result["changed_line_num"] = line.changed_line_num
            if line.changed_segments:
                result["changed_segments"] = [
                    {"text": seg.text, "status": "unchanged" if seg.status == "equal" else seg.status}
                    for seg in line.changed_segments
                ]
        
        return result


def validate_input(original: str, changed: str) -> Optional[str]:
    """
    Validate input text for security and performance.
    
    Args:
        original: Original text content
        changed: Changed text content
    
    Returns:
        Error message if validation fails, None if valid
    """
    # Check input size
    total_size = len(original) + len(changed)
    if total_size > MAX_INPUT_SIZE:
        return f"Total input size ({total_size} chars) exceeds maximum ({MAX_INPUT_SIZE} chars)"
    
    # Count lines
    original_lines = original.split('\n') if original else []
    changed_lines = changed.split('\n') if changed else []
    
    if len(original_lines) > MAX_LINES:
        return f"Original file has {len(original_lines)} lines, exceeds maximum ({MAX_LINES})"
    if len(changed_lines) > MAX_LINES:
        return f"Changed file has {len(changed_lines)} lines, exceeds maximum ({MAX_LINES})"
    
    return None


def compute_character_diff(original: str, changed: str) -> List[DiffSegment]:
    """
    Compute character-level differences between two strings.

    Uses SequenceMatcher to find matching blocks and identify
    insertions, deletions, and replacements at character level.

    Args:
        original: Original string
        changed: Changed string

    Returns:
        List of DiffSegment objects representing character-level changes
    """
    if original == changed:
        return [DiffSegment(original, "equal")]

    if not original:
        return [DiffSegment(changed, "insert")]

    if not changed:
        return [DiffSegment(original, "delete")]

    matcher = SequenceMatcher(None, original, changed)
    segments = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            segments.append(DiffSegment(original[i1:i2], "equal"))
        elif tag == "insert":
            segments.append(DiffSegment(changed[j1:j2], "insert"))
        elif tag == "delete":
            segments.append(DiffSegment(original[i1:i2], "delete"))
        elif tag == "replace":
            segments.append(DiffSegment(original[i1:i2], "delete"))
            segments.append(DiffSegment(changed[j1:j2], "insert"))

    return segments

def compute_character_diff_for_changed(original: str, changed: str) -> List[DiffSegment]:
    """
    Compute character-level differences for the changed side.

    This function takes the perspective of the changed file, showing:
    - Equal segments: text that exists in both files
    - Insert segments: text that was added in the changed file
    - Delete segments: text that was removed from the original (shown as missing)

    Args:
        original: Original string
        changed: Changed string

    Returns:
        List of DiffSegment objects representing character-level changes from changed perspective
    """
    if original == changed:
        return [DiffSegment(changed, "equal")]

    if not original:
        return [DiffSegment(changed, "insert")]

    if not changed:
        return [DiffSegment("", "equal")]  # Empty string for changed side

    # Compute the diff from original to changed
    matcher = SequenceMatcher(None, original, changed)
    segments = []
    current_pos = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            # Text that exists in both files
            segments.append(DiffSegment(changed[j1:j2], "equal"))
            current_pos = j2
        elif tag == "insert":
            # Text that was inserted in changed
            segments.append(DiffSegment(changed[j1:j2], "insert"))
            current_pos = j2
        elif tag == "delete":
            # Text that was deleted from original (doesn't exist in changed)
            # Add empty segment to maintain position
            segments.append(DiffSegment("", "equal"))
            current_pos = j1  # Stay at same position
        elif tag == "replace":
            # Text that was replaced
            # Add empty segment for deleted text
            segments.append(DiffSegment("", "equal"))
            # Add inserted text
            segments.append(DiffSegment(changed[j1:j2], "insert"))
            current_pos = j2

    return segments

def compute_character_diff_for_original(original: str, changed: str) -> List[DiffSegment]:
    """
    Compute character-level differences for the original side.

    This function takes the perspective of the original file, showing:
    - Equal segments: text that exists in both files
    - Delete segments: text that was removed from the original
    - Insert segments: text that was added in the changed (shown as missing)

    Args:
        original: Original string
        changed: Changed string

    Returns:
        List of DiffSegment objects representing character-level changes from original perspective
    """
    if original == changed:
        return [DiffSegment(original, "equal")]

    if not original:
        return [DiffSegment("", "equal")]  # Empty string for original side

    if not changed:
        return [DiffSegment(original, "delete")]

    # Compute the diff from original to changed
    matcher = SequenceMatcher(None, original, changed)
    segments = []
    current_pos = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            # Text that exists in both files
            segments.append(DiffSegment(original[i1:i2], "equal"))
            current_pos = i2
        elif tag == "insert":
            # Text that was inserted in changed (doesn't exist in original)
            # Add empty segment to maintain position
            segments.append(DiffSegment("", "equal"))
            current_pos = i1  # Stay at same position
        elif tag == "delete":
            # Text that was deleted from original
            segments.append(DiffSegment(original[i1:i2], "delete"))
            current_pos = i2
        elif tag == "replace":
            # Text that was replaced
            # Add deleted text
            segments.append(DiffSegment(original[i1:i2], "delete"))
            # Add empty segment for inserted text
            segments.append(DiffSegment("", "equal"))
            current_pos = i2

    return segments


def compute_diff(original: str, changed: str) -> DiffResult:
    """
    Compute a VSCode/Git-style side-by-side diff of two texts.

    This function:
    1. Splits both texts into lines
    2. Uses SequenceMatcher to find aligned line sequences
    3. For modified lines, computes character-level differences
    4. Returns a structured diff result with statistics

    Args:
        original: Original text content
        changed: Changed text content

    Returns:
        DiffResult object containing diff lines and statistics
    """
    # Validate inputs
    validation_error = validate_input(original, changed)
    if validation_error:
        logger.warning(f"Diff input validation failed: {validation_error}")
        # Return empty diff on validation failure
        return DiffResult([], DiffStatistics(0, 0, 0, 0, 0, 0))

    # Handle empty inputs
    if not original and not changed:
        return DiffResult([], DiffStatistics(0, 0, 0, 0, 0, 0))

    # Split into lines, preserving empty lines
    original_lines = original.split('\n') if original else []
    changed_lines = changed.split('\n') if changed else []

    # Compute line-level diff using SequenceMatcher
    matcher = SequenceMatcher(None, original_lines, changed_lines)

    diff_lines: List[DiffLine] = []
    orig_idx = 0
    changed_idx = 0
    added_count = 0
    removed_count = 0
    modified_count = 0
    unchanged_count = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            # Unchanged lines
            for idx in range(i1, i2):
                line_text = original_lines[idx]
                diff_lines.append(DiffLine(
                    line_type="unchanged",
                    original_text=line_text,
                    original_line_num=idx + 1,
                    changed_text=line_text,
                    changed_line_num=idx + 1,
                ))
                unchanged_count += 1
            orig_idx = i2
            changed_idx = j2

        elif tag == "insert":
            # Added lines - include empty placeholder on original side
            for idx in range(j1, j2):
                line_text = changed_lines[idx]
                # Create empty placeholder for original side
                original_placeholder = ""
                original_segments = [DiffSegment(original_placeholder, "equal")]

                diff_lines.append(DiffLine(
                    line_type="added",
                    original_text=original_placeholder,
                    original_line_num=idx + 1,
                    changed_text=line_text,
                    changed_line_num=idx + 1,
                    original_segments=original_segments,
                    changed_segments=[DiffSegment(line_text, "insert")],
                ))
                added_count += 1
            changed_idx = j2

        elif tag == "delete":
            # Removed lines - include empty placeholder on changed side
            for idx in range(i1, i2):
                line_text = original_lines[idx]
                # Create empty placeholder for changed side
                changed_placeholder = ""
                changed_segments = [DiffSegment(changed_placeholder, "equal")]

                diff_lines.append(DiffLine(
                    line_type="removed",
                    original_text=line_text,
                    original_line_num=idx + 1,
                    changed_text=changed_placeholder,
                    changed_line_num=idx + 1,
                    original_segments=[DiffSegment(line_text, "delete")],
                    changed_segments=changed_segments,
                ))
                removed_count += 1
            orig_idx = i2

        elif tag == "replace":
            # Modified lines - need character-level diff
            # Use a better alignment strategy by finding matching pairs
            orig_len = i2 - i1
            changed_len = j2 - j1

            # Find the best alignment between original and changed lines
            # We'll pair lines based on their content similarity
            for idx in range(max(orig_len, changed_len)):
                orig_line = original_lines[i1 + idx] if idx < orig_len else None
                changed_line = changed_lines[j1 + idx] if idx < changed_len else None

                if orig_line is not None and changed_line is not None:
                    # Both lines exist - compute character-level diff
                    # For original side: show what's deleted from original (from original perspective)
                    # This ensures we only show text that actually exists in the original file
                    original_segments = compute_character_diff_for_original(orig_line, changed_line)
                    # For changed side: show what's inserted into changed (from changed perspective)
                    # This ensures we only show text that actually exists in the changed file
                    changed_segments = compute_character_diff_for_changed(orig_line, changed_line)

                    diff_lines.append(DiffLine(
                        line_type="modified",
                        original_text=orig_line,
                        original_line_num=i1 + idx + 1,
                        changed_text=changed_line,
                        changed_line_num=j1 + idx + 1,
                        original_segments=original_segments,
                        changed_segments=changed_segments,
                    ))
                    modified_count += 1

                elif orig_line is not None:
                    # Original line only - treat as removed with placeholder
                    changed_placeholder = ""
                    changed_segments = [DiffSegment(changed_placeholder, "equal")]

                    diff_lines.append(DiffLine(
                        line_type="removed",
                        original_text=orig_line,
                        original_line_num=i1 + idx + 1,
                        changed_text=changed_placeholder,
                        changed_line_num=i1 + idx + 1,
                        original_segments=[DiffSegment(orig_line, "delete")],
                        changed_segments=changed_segments,
                    ))
                    removed_count += 1

                else:
                    # Changed line only - treat as added with placeholder
                    original_placeholder = ""
                    original_segments = [DiffSegment(original_placeholder, "equal")]

                    diff_lines.append(DiffLine(
                        line_type="added",
                        original_text=original_placeholder,
                        original_line_num=j1 + idx + 1,
                        changed_text=changed_line,
                        changed_line_num=j1 + idx + 1,
                        original_segments=original_segments,
                        changed_segments=[DiffSegment(changed_line, "insert")],
                    ))
                    added_count += 1

            orig_idx = i2
            changed_idx = j2

    statistics = DiffStatistics(
        total_original=len(original_lines),
        total_changed=len(changed_lines),
        added=added_count,
        removed=removed_count,
        modified=modified_count,
        unchanged=unchanged_count,
    )

    return DiffResult(diff_lines, statistics)


def format_diff_for_frontend(diff_result: DiffResult) -> Dict[str, Any]:
    """
    Format diff result for frontend consumption.
    
    Args:
        diff_result: DiffResult object from compute_diff
    
    Returns:
        Dictionary suitable for JSON response to frontend
    """
    return diff_result.to_dict()