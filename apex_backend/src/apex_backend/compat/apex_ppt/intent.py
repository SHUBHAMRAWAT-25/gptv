"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.intent`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.intent', "apex_backend.libs.apex_ppt.intent")
from apex_backend.libs.apex_ppt.intent import *  # noqa: F403
