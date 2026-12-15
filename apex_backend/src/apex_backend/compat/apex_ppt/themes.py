"""Shim — themes live in ``apex_backend.libs.apex_ppt.themes``."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.themes', "apex_backend.libs.apex_ppt.themes")
from apex_backend.libs.apex_ppt.themes import (  # noqa: F401
    DEFAULT_THEME,
    Theme,
    TypographySpec,
    _THEMES,
    all_theme_names,
    get_theme,
)
