"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.renderer`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.renderer', "apex_backend.libs.apex_ppt.renderer")
from apex_backend.libs.apex_ppt.renderer import *  # noqa: F403
