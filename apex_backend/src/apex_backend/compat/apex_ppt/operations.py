"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.operations`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.operations', "apex_backend.libs.apex_ppt.operations")
from apex_backend.libs.apex_ppt.operations import *  # noqa: F403
