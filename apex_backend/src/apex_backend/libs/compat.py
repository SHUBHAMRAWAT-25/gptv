"""Compatibility helpers for deprecated import paths."""

from __future__ import annotations

import os
import warnings

_warned: set[str] = set()


def warn_root_shim(name: str, target: str) -> None:
    """Warn once per process when a Python-root shim is imported."""
    if os.environ.get("APEX_SILENCE_SHIM_WARNINGS", "").strip().lower() in ("1", "true", "yes"):
        return
    if name in _warned:
        return
    _warned.add(name)
    warnings.warn(
        f"Importing `{name}` from the repo Python root is deprecated; use `{target}` instead.",
        DeprecationWarning,
        stacklevel=3,
    )