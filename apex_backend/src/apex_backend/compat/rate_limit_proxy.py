"""Compatibility shim — canonical: `apex_backend.scripts.ops.rate_limit_proxy`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('rate_limit_proxy', "apex_backend.scripts.ops.rate_limit_proxy")
from apex_backend.scripts.ops.rate_limit_proxy import *  # noqa: F403
