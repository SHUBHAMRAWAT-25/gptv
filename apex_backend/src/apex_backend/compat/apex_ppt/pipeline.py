"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.pipeline`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.pipeline', "apex_backend.libs.apex_ppt.pipeline")
from apex_backend.libs.apex_ppt.pipeline import *  # noqa: F403
