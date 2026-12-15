"""
PPT Creator validator.

This module implements validation rules for deck plans and generated decks,
ensuring compliance with manifest requirements and quality standards.
"""

from typing import List, Dict, Any
from .schemas import DeckPlan, Manifest
from .errors import PptValidationError

class Issue:
    """Validation issue with severity and location."""

    def __init__(self, level: str, slide_id: str, code: str, message: str):
        self.level = level  # "BLOCKING" or "WARN"
        self.slide_id = slide_id
        self.code = code
        self.message = message

    def to_dict(self) -> Dict[str, Any]:
        """Convert issue to dict for API responses."""
        return {
            "level": self.level,
            "slide_id": self.slide_id,
            "code": self.code,
            "message": self.message,
        }

class Validator:
    """
    Deck plan and deck validator.

    The validator checks:
    - Mandatory sections present and in order
    - Per-placeholder limits (max_chars, max_bullets, etc.)
    - Unresolved "[TBC]" items
    - Number consistency
    - Forbidden content (empty slides, lorem ipsum, etc.)
    """

    def __init__(self):
        """Initialize the validator."""
        pass

    def validate_plan(self, plan: DeckPlan, manifest: Manifest) -> List[Issue]:
        """
        Validate a deck plan against manifest rules.

        Args:
            plan: Deck plan to validate
            manifest: Meeting manifest with validation rules

        Returns:
            List of validation issues (empty if valid)
        """
        raise NotImplementedError("Plan validation not implemented in Phase 1")