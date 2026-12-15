"""Repo root (``llm.env`` directory) for scripts living inside the package."""

from __future__ import annotations

from pathlib import Path


def repo_root_from_here(file: str | Path) -> Path:
    """Repo root = directory containing the ``apex_backend`` package folder."""
    p = Path(file).resolve()
    for ancestor in p.parents:
        if (ancestor / "apex_backend" / "main.py").is_file():
            return ancestor
    if (p.parent.parent / "main.py").is_file():
        return p.parents[2]
    return p.parents[1]