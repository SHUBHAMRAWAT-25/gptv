"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.example_usage`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.example_usage', "apex_backend.libs.apex_ppt.example_usage")
from apex_backend.libs.apex_ppt.example_usage import *  # noqa: F403
