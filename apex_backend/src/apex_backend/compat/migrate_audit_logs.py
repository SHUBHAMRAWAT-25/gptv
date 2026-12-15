"""Compatibility shim — canonical: `apex_backend.scripts.ops.migrate_audit_logs`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('migrate_audit_logs', "apex_backend.scripts.ops.migrate_audit_logs")
from apex_backend.scripts.ops.migrate_audit_logs import *  # noqa: F403
