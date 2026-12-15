"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.render_config`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.render_config', "apex_backend.libs.apex_ppt.render_config")
from apex_backend.libs.apex_ppt.render_config import *  # noqa: F403
