"""Compatibility shim — canonical: `apex_backend.libs.apex_ppt.template_chooser`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('apex_ppt.template_chooser', "apex_backend.libs.apex_ppt.template_chooser")
from apex_backend.libs.apex_ppt.template_chooser import *  # noqa: F403
