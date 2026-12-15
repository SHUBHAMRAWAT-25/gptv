"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.content`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.content', "apex_backend.libs.apex_ppt.content")
from apex_backend.libs.apex_ppt.content import *  # noqa: F403
