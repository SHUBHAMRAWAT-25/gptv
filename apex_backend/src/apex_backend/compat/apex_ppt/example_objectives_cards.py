"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.example_objectives_cards`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.example_objectives_cards', "apex_backend.libs.apex_ppt.example_objectives_cards")
from apex_backend.libs.apex_ppt.example_objectives_cards import *  # noqa: F403
