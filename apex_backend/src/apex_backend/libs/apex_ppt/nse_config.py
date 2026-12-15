"""
NSE Configuration module for PPT generation.

This module provides configuration support for the NSE presentation design
based on NSE_AIML_Policy_SCOT_Approval_6862.pptx.
"""

from __future__ import annotations

import os
from typing import Optional


def get_nse_theme_name() -> str:
    """Get the NSE theme name from environment or default."""
    theme = os.environ.get("NSE_PPT_THEME", "").strip().lower()
    if theme in ("nse_blue", "nse_dark_blue", "nse_professional"):
        return theme
    return "nse_blue"


def get_nse_design_path() -> str:
    """Get the NSE design JSON path."""
    from apex_backend.libs.paths import pptx_templates_dir

    return str(pptx_templates_dir() / "nse_design.json")


def is_nse_design_enabled() -> bool:
    """Check if NSE design is enabled via environment variable."""
    return os.environ.get("NSE_PPT_ENABLED", "").strip().lower() in ("1", "true", "yes")


def get_nse_base_template_path() -> Optional[str]:
    """Get the NSE base template PPTX path if configured."""
    path = os.environ.get("NSE_PPT_BASE_TEMPLATE", "").strip()
    if path and os.path.isfile(path):
        return path
    return None