"""Knowledge Base is inert with the flag off and switches on from env at call time."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex_backend.features.knowledge_base import get_knowledge_base_settings, wants_knowledge_base

SRC = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("KNOWLEDGE_BASE_ENABLED", "QDRANT_URL", "QDRANT_API_KEY", "RERANK_SERVICE_URL"):
        monkeypatch.delenv(k, raising=False)


def test_default_is_off():
    s = get_knowledge_base_settings()
    assert s.enabled is False
    assert s.configured is False


def test_hint_ignored_when_off():
    assert wants_knowledge_base("knowledge base") is False


def test_flag_read_at_call_time(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_BASE_ENABLED", "true")
    assert wants_knowledge_base("Knowledge Base ") is True
    monkeypatch.setenv("KNOWLEDGE_BASE_ENABLED", "0")
    assert wants_knowledge_base("knowledge base") is False


@pytest.mark.parametrize("hint", [None, "", "pdf summary", "deep research", "knowledge"])
def test_other_modes_never_route_to_kb(monkeypatch, hint):
    monkeypatch.setenv("KNOWLEDGE_BASE_ENABLED", "1")
    assert wants_knowledge_base(hint) is False


def test_reuses_existing_shared_keys(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_BASE_ENABLED", "1")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:8080/qdrant/")
    monkeypatch.setenv("RERANK_SERVICE_URL", "http://127.0.0.1:8080/reranking/rerank")
    s = get_knowledge_base_settings()
    assert s.qdrant_url == "http://127.0.0.1:8080/qdrant"
    assert s.rerank_url.endswith("/reranking/rerank")
    assert s.collection == "knowledge_base" and s.configured is True


def test_light_import_has_no_heavy_side_effects():
    """Importing the entry points must not pull in qdrant_client, httpx clients or the LLM client."""
    code = (
        "import sys; import apex_backend.features.knowledge_base as kb; "
        "import apex_backend.features.knowledge_base.intent; "
        "bad=[m for m in ('qdrant_client','apex_backend.libs.llm.client',"
        "'apex_backend.features.knowledge_base.service') if m in sys.modules]; print(bad)"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=SRC, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


def test_status_route(monkeypatch):
    from apex_backend.features.knowledge_base.router import router

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    monkeypatch.setenv("KNOWLEDGE_BASE_ENABLED", "1")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:6333")
    assert c.get("/knowledge-base/status").json() == {"enabled": True, "configured": True}


def test_sync_refuses_when_off(monkeypatch, capsys):
    import apex_backend.config.env_bootstrap as boot
    from apex_backend.features.knowledge_base.ingest import sync

    monkeypatch.setattr(boot, "load_monorepo_env", lambda *a, **k: [])  # ignore any local llm.env
    assert sync.main([]) == 2
    assert "KNOWLEDGE_BASE_ENABLED is off" in capsys.readouterr().err


def test_nse_proxy_needs_host_and_port(monkeypatch):
    monkeypatch.delenv("NSE_PROXY_HOST", raising=False)
    monkeypatch.delenv("NSE_PROXY_PORT", raising=False)
    assert get_knowledge_base_settings().nse_proxy_url == ""
    monkeypatch.setenv("NSE_PROXY_HOST", "proxy.test")
    assert get_knowledge_base_settings().nse_proxy_url == ""
    monkeypatch.setenv("NSE_PROXY_PORT", "8080")
    assert get_knowledge_base_settings().nse_proxy_url == "http://proxy.test:8080"


@pytest.mark.parametrize(
    "flag, hint, allowed",
    [
        ("true", "knowledge base", False),
        ("false", "knowledge base", True),
        ("true", None, True),
        ("true", "deep research", True),
    ],
)
def test_no_earlier_conversation_offer_in_knowledge_base(monkeypatch, flag, hint, allowed):
    """The Knowledge Base goes straight to its search; other chats may still be asked."""
    from apex_backend.chat import agent_thread

    monkeypatch.setenv("KNOWLEDGE_BASE_ENABLED", flag)
    monkeypatch.setattr(agent_thread, "_explicit_files_in_request", lambda _i: [])
    instruction = SimpleNamespace(hint=hint, ppt_options=None)
    assert agent_thread._past_context_offer_allowed(instruction) is allowed
