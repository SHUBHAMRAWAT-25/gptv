"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.nse_styling`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.nse_styling', "apex_backend.libs.apex_ppt.nse_styling")
from apex_backend.libs.apex_ppt.nse_styling import *  # noqa: F403
