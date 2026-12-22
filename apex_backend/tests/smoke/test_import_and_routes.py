"""Smoke test (refactor plan step 1): every module imports and no route disappears."""

from __future__ import annotations

import importlib
import os
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[2] / "app"  # apex_backend/app
SKIP_DIRS = {"__pycache__", "ppt_test_output"}

# Modules that cannot be imported in a plain test run, and why.
NOT_IMPORTABLE = {
    "app.features.mcp.mcp_server": "runs as its own process; needs mcp<2 (FastMCP)",
    "app.features.reports.mailer.config": "run from workers/mailer (imports db_config)",
}
NEEDS_PYDANTIC_SETTINGS = "app.features.ppt.creator"  # optional in main.py (pydantic v1 API)


def _modules() -> list[str]:
    out = []
    for p in sorted(PKG.rglob("*.py")):
        rel = p.relative_to(PKG.parent).with_suffix("")
        if set(rel.parts) & SKIP_DIRS:
            continue
        out.append(".".join(rel.parts).removesuffix(".__init__"))
    return out


def _has_pydantic_settings() -> bool:
    """ppt_creator uses the pydantic v1 BaseSettings import (main.py loads it only if it works)."""
    try:
        from pydantic import BaseSettings  # noqa: F401
        return True
    except ImportError:
        return False


@pytest.mark.parametrize("name", _modules())
def test_module_imports(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if name in NOT_IMPORTABLE:
        pytest.skip(NOT_IMPORTABLE[name])
    if name.startswith(NEEDS_PYDANTIC_SETTINGS) and not _has_pydantic_settings():
        pytest.skip("ppt_creator needs the pydantic v1 BaseSettings API")
    monkeypatch.setenv("FEEDBACK_DATABASE_URL", os.environ.get("FEEDBACK_DATABASE_URL") or "sqlite:///:memory:")
    monkeypatch.setenv("APEX_SILENCE_SHIM_WARNINGS", "1")
    importlib.import_module(name)


def test_no_route_disappeared(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FEEDBACK_DATABASE_URL", os.environ.get("FEEDBACK_DATABASE_URL") or "sqlite:///:memory:")
    from app.main import app

    have = set(app.openapi()["paths"])
    want = set((Path(__file__).with_name("routes_snapshot.txt")).read_text(encoding="utf-8").split())
    # /memory/* is added when the app starts (lifespan), not at import time.
    want = {p for p in want if not p.startswith("/memory/")}
    missing = sorted(want - have)
    assert not missing, f"{len(missing)} routes missing, e.g. {missing[:5]}"
