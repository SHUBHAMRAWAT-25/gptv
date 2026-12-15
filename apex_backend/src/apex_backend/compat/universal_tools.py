"""Compatibility shim — canonical: `apex_backend.libs.tools`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('universal_tools', "apex_backend.libs.tools")
from apex_backend.libs.tools import *  # noqa: F403
