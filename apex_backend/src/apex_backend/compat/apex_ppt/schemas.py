"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.schemas`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.schemas', "apex_backend.libs.apex_ppt.schemas")
from apex_backend.libs.apex_ppt.schemas import *  # noqa: F403
