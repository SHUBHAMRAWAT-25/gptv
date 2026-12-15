"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.nse_config`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.nse_config', "apex_backend.libs.apex_ppt.nse_config")
from apex_backend.libs.apex_ppt.nse_config import *  # noqa: F403
