"""Compatibility shim — canonical: `apex_backend.libs.llm`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('llm_client', "apex_backend.libs.llm")
from apex_backend.libs.llm import *  # noqa: F403
