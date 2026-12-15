"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.llm_json`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.llm_json', "apex_backend.libs.apex_ppt.llm_json")
from apex_backend.libs.apex_ppt.llm_json import *  # noqa: F403
