"""Compatibility shim — canonical: `apex_backend.core.code_generation_policy`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('code_generation_policy', "apex_backend.core.code_generation_policy")
from apex_backend.core.code_generation_policy import *  # noqa: F403
