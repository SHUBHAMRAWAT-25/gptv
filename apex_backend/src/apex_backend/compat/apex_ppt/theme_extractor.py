"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.theme_extractor`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.theme_extractor', "apex_backend.libs.apex_ppt.theme_extractor")
from apex_backend.libs.apex_ppt.theme_extractor import *  # noqa: F403
