"""Filesystem paths for the APEX repo (``llm.env``) and package (``resources/``)."""

from __future__ import annotations

from pathlib import Path

_PKG_LIBS = Path(__file__).resolve().parent
_PKG_ROOT = _PKG_LIBS.parent
REPO_ROOT = _PKG_ROOT.parent.parent


def repo_root() -> Path:
    """Directory containing ``llm.env`` and ``pyproject.toml`` (parent of ``src/``)."""
    return REPO_ROOT


def package_root() -> Path:
    return _PKG_ROOT


def resources_dir() -> Path:
    return _PKG_ROOT / "resources"


def pptx_templates_dir() -> Path:
    canonical = resources_dir() / "pptx_templates"
    if canonical.is_dir():
        return canonical
    legacy = repo_root() / "pptx_templates"
    return legacy