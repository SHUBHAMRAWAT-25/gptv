"""Compatibility shim — canonical: `apex_backend.libs.ppt.design`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('ppt_design', "apex_backend.libs.ppt.design")
from apex_backend.libs.ppt.design import *  # noqa: F403
