"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.state`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.state', "apex_backend.libs.apex_ppt.state")
from apex_backend.libs.apex_ppt.state import *  # noqa: F403
