"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.planner`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.planner', "apex_backend.libs.apex_ppt.planner")
from apex_backend.libs.apex_ppt.planner import *  # noqa: F403
