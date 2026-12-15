"""Compatibility shim — canonical: `apex_backend.core.guardrail_blocks`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('guardrail_blocks', "apex_backend.core.guardrail_blocks")
from apex_backend.core.guardrail_blocks import *  # noqa: F403
