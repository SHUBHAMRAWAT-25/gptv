"""
PPT Creator feature module for APEX NSEGPT.

This module implements a PowerPoint generation system for NSE governance meetings
(SCOT, ARB, ARCC) using an on-prem Qwen3-Next-80B model.

Key components:
- Template registry for meeting-specific templates and manifests
- Job management for tracking PPT generation workflows
- Planner that generates deck plans as JSON
- Deterministic renderer using python-pptx
- Validation and QA pipeline
"""

from .config import get_ppt_settings
from .router import router as ppt_router
from .errors import PptError, PptValidationError, PptTemplateMismatchError
from .schemas import Manifest, SlideSpec, PlaceholderSpec, ValidationRules

__version__ = "1.0.0"
__all__ = [
    "get_ppt_settings",
    "ppt_router",
    "PptError",
    "PptValidationError",
    "PptTemplateMismatchError",
    "Manifest",
    "SlideSpec",
    "PlaceholderSpec",
    "ValidationRules",
]