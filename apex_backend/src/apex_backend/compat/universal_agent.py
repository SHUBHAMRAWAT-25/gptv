"""Compatibility shim — canonical: `apex_backend.libs.agent`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('universal_agent', "apex_backend.libs.agent")
from apex_backend.libs.agent import *  # noqa: F403
