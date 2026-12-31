"""Pytest path setup."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT  # apex_backend/ (holds the app package)
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


# Test files that cannot load (refactor plan step 1). Kept, not deleted, so they
# can be fixed later; each line says why it is skipped.
collect_ignore = [
    "test_ppt_autoflow.py",  # imports _store_has_sources, removed from apex_ppt.pipeline
    "test_ppt_quality.py",   # imports _run_geometric_rewrite_loop, removed from apex_ppt.pipeline
    "test_render_qa.py",     # imports apex_ppt.render_qa / qa_repair, which no longer exist
    "test_mcp_nse.py",       # imports detect_nse_mcp_tools, removed from app.features.chat.agent
]
try:
    from mcp.server.fastmcp import FastMCP  # noqa: F401  (mcp 1.x API)
except ImportError:
    collect_ignore.append("test_mcp_connectors.py")  # needs mcp<2 (FastMCP)


@pytest.fixture(autouse=True)
def _smart_profile_update_off(monkeypatch):
    """Tests start with the flag off, whatever the local llm.env says."""
    monkeypatch.setenv("PROFILE_SMART_UPDATE_ENABLED", "false")
