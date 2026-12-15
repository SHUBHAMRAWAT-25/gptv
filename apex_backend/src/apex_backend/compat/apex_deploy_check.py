"""Compatibility shim — canonical: `apex_backend.scripts.ops.apex_deploy_check`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_deploy_check', "apex_backend.scripts.ops.apex_deploy_check")
from apex_backend.scripts.ops.apex_deploy_check import *  # noqa: F403
