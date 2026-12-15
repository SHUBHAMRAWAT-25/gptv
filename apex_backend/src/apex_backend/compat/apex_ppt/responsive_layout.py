"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.responsive_layout`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.responsive_layout', "apex_backend.libs.apex_ppt.responsive_layout")
from apex_backend.libs.apex_ppt.responsive_layout import *  # noqa: F403
