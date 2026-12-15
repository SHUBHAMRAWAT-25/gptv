"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.profile`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.profile', "apex_backend.libs.apex_ppt.profile")
from apex_backend.libs.apex_ppt.profile import *  # noqa: F403
