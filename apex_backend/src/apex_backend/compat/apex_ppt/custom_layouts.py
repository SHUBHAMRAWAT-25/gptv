"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.custom_layouts`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.custom_layouts', "apex_backend.libs.apex_ppt.custom_layouts")
from apex_backend.libs.apex_ppt.custom_layouts import *  # noqa: F403
