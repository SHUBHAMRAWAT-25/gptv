"""Compatibility shim — canonical: `apex_backend.services.orchestrators.mom`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('mom_orchestrator', "apex_backend.services.orchestrators.mom")
from apex_backend.services.orchestrators.mom import *  # noqa: F403
