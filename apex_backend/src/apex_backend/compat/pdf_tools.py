"""Compatibility shim — canonical: `apex_backend.libs.pdf.tools`."""

from apex_backend.libs.compat import warn_root_shim

warn_root_shim('pdf_tools', "apex_backend.libs.pdf.tools")
from apex_backend.libs.pdf.tools import *  # noqa: F403
