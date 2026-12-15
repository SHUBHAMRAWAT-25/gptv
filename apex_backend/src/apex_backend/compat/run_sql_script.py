"""Compatibility shim — canonical: `apex_backend.scripts.ops.run_sql_script`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('run_sql_script', "apex_backend.scripts.ops.run_sql_script")
from apex_backend.scripts.ops.run_sql_script import *  # noqa: F403
