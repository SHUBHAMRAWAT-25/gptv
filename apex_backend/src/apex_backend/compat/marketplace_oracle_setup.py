"""Compatibility shim — canonical: `apex_backend.scripts.ops.marketplace_oracle_setup`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('marketplace_oracle_setup', "apex_backend.scripts.ops.marketplace_oracle_setup")
from apex_backend.scripts.ops.marketplace_oracle_setup import *  # noqa: F403
