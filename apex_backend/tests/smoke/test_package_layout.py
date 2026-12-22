"""Smoke tests after backend restructure."""

from pathlib import Path


def test_chat_router_shim():
    from app.features.chat.endpoints import router as endpoints_router
    from app.features.chat.endpoints import router as api_chat_router

    assert api_chat_router is endpoints_router
    paths = {getattr(r, "path", "") for r in endpoints_router.routes}
    assert "/chat" in paths


def test_health_router_shim():
    from app.api.v1.endpoints.health import router as impl
    from app.api.v1.endpoints.health import router as health_router

    assert health_router is impl


def test_tools_llm_agent_shims():
    from app.features.chat import tools as tools_pkg
    from app.shared import llm as llm_pkg
    from app.features.chat import agent as agent_pkg
    from app.features.chat.tools import FileStore, TOOLS
    from app.features.chat.tools import FileStore as FS2

    assert FileStore is FS2
    assert TOOLS is tools_pkg.TOOLS
    from app.shared.llm import stream_chat
    from app.shared.llm import stream_chat as sc2

    assert stream_chat is sc2
    from app.features.chat.agent import run_agent
    from app.features.chat.agent import run_agent as ra2

    assert run_agent is ra2


def test_archive_not_on_import_path():
    root = Path(__file__).resolve().parents[2]
    nested = root / "app" / "app"
    assert not nested.exists()


def test_pdf_ppt_orchestrator_canonical():
    from app.features.ppt.orchestrator import run_ppt_generation
    from app.features.ppt.orchestrator import run_ppt_generation as canonical

    assert run_ppt_generation is canonical
    from app.shared.pdf.tools import PDFIndex
    from app.shared.pdf.tools import PDFIndex as PDFIndex2

    assert PDFIndex is PDFIndex2
    from app.shared.pdf import generate_pdf_from_markdown
    from app.shared.pdf.generation import generate_pdf_from_markdown as gen2

    assert generate_pdf_from_markdown is gen2


def test_reports_mailer_moved():
    pkg = Path(__file__).resolve().parents[2] / "app"
    assert (pkg / "features" / "reports" / "mailer" / "mailer.py").exists()
    assert not (pkg / "workers").exists()