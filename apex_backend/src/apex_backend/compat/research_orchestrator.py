"""Compatibility shim — canonical: `apex_backend.services.orchestrators.research`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('research_orchestrator', "apex_backend.services.orchestrators.research")
from apex_backend.services.orchestrators.research import *  # noqa: F403
