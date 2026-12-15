"""Smoke tests after backend restructure."""

from pathlib import Path


def test_chat_router_shim():
    from apex_backend.chat.endpoints import router as endpoints_router
    from apex_backend.api.v1.endpoints.chat import router as api_chat_router

    assert api_chat_router is endpoints_router
    paths = {getattr(r, "path", "") for r in endpoints_router.routes}
    assert "/chat" in paths


def test_health_router_shim():
    from apex_backend.api.v1.endpoints.health import router as impl
    from apex_backend.api.v1.endpoints.health import router as health_router

    assert health_router is impl


def test_tools_llm_agent_shims():
    from apex_backend.libs import tools as tools_pkg
    from apex_backend.libs import llm as llm_pkg
    from apex_backend.libs import agent as agent_pkg
    from universal_tools import FileStore, TOOLS
    from apex_backend.libs.tools import FileStore as FS2

    assert FileStore is FS2
    assert TOOLS is tools_pkg.TOOLS
    from llm_client import stream_chat
    from apex_backend.libs.llm import stream_chat as sc2

    assert stream_chat is sc2
    from universal_agent import run_agent
    from apex_backend.libs.agent import run_agent as ra2

    assert run_agent is ra2


def test_archive_not_on_import_path():
    root = Path(__file__).resolve().parents[3]
    nested = root / "src" / "apex_backend" / "apex_backend"
    assert not nested.exists()


def test_pdf_ppt_orchestrator_canonical():
    from ppt_orchestrator import run_ppt_generation
    from apex_backend.services.orchestrators.ppt import run_ppt_generation as canonical

    assert run_ppt_generation is canonical
    from pdf_tools import PDFIndex
    from apex_backend.libs.pdf.tools import PDFIndex as PDFIndex2

    assert PDFIndex is PDFIndex2
    from apex_backend.libs.pdf import generate_pdf_from_markdown
    from apex_backend.libs.pdf.generation import generate_pdf_from_markdown as gen2

    assert generate_pdf_from_markdown is gen2


def test_workers_mailer_moved():
    pkg = Path(__file__).resolve().parents[2]
    assert (pkg / "workers" / "mailer" / "mailer.py").exists()
    assert not (pkg.parent / "mailer" / "mailer.py").exists()