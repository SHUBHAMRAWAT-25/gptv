"""Compatibility shim — canonical: `apex_backend.config.env_bootstrap`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('env_bootstrap', "apex_backend.config.env_bootstrap")
from apex_backend.config.env_bootstrap import *  # noqa: F403
