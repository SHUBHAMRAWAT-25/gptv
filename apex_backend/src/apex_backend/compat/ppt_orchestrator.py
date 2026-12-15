"""Compatibility shim — use ``apex_backend.services.orchestrators.ppt``."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim("ppt_orchestrator", "apex_backend.services.orchestrators.ppt")
from apex_backend.services.orchestrators.ppt import (  # noqa: F401
    PptCallbacks,
    run_ppt_generation,
)

__all__ = ["PptCallbacks", "run_ppt_generation"]
