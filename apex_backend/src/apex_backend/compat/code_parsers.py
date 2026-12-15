"""Compatibility shim — canonical: `apex_backend.libs.code_parsers`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('code_parsers', "apex_backend.libs.code_parsers")
from apex_backend.libs.code_parsers import *  # noqa: F403
