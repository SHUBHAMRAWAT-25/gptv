"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.nse_theme`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.nse_theme', "apex_backend.libs.apex_ppt.nse_theme")
from apex_backend.libs.apex_ppt.nse_theme import *  # noqa: F403
