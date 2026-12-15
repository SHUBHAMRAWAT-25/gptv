"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.prompts`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.prompts', "apex_backend.libs.apex_ppt.prompts")
from apex_backend.libs.apex_ppt.prompts import *  # noqa: F403
