"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.qa`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.qa', "apex_backend.libs.apex_ppt.qa")
from apex_backend.libs.apex_ppt.qa import *  # noqa: F403
