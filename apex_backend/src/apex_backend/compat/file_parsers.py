"""Compatibility shim — canonical: `apex_backend.libs.file_parsers`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('file_parsers', "apex_backend.libs.file_parsers")
from apex_backend.libs.file_parsers import *  # noqa: F403
