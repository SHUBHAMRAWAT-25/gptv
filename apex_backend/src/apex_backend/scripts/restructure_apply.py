#!/usr/bin/env python3
"""One-shot restructure: api/v1, tools/, llm/, agent/, marketplace paths, workers, app factory."""

from __future__ import annotations

import re
import shutil
import textwrap
from pathlib import Path

from apex_backend.scripts._repo_root import repo_root_from_here

ROOT = repo_root_from_here(__file__)
PKG = ROOT / "apex_backend"


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def shim_module(old_path: Path, body: str) -> None:
    write(old_path, body + "\n")


def migrate_routes_to_api_v1() -> None:
    endpoints = PKG / "api" / "v1" / "endpoints"
    endpoints.mkdir(parents=True, exist_ok=True)
    (PKG / "api" / "v1" / "__init__.py").write_text("", encoding="utf-8")
    (PKG / "api" / "__init__.py").write_text("", encoding="utf-8")

    route_map = {
        "routes_health": "health",
        "routes_upload": "upload",
        "routes_conversations": "conversations",
        "routes_tts": "tts",
        "routes_audit": "audit",
        "routes_feedback": "feedback",
        "routes_email": "email",
        "routes_feature_audit": "feature_audit",
        "routes_ticker": "ticker",
        "routes_test": "test",
        "routes_diff": "diff",
        "routes_ppt_templates": "ppt_templates",
        "routes_mcp": "mcp",
    }

    for old_name, new_name in route_map.items():
        src = PKG / f"{old_name}.py"
        if not src.exists():
            continue
        dest = endpoints / f"{new_name}.py"
        if not dest.exists():
            text = src.read_text(encoding="utf-8")
            if text.strip().startswith('"""Compatibility shim'):
                text = __import__(
                    "importlib.util", fromlist=["util"]
                ).util.spec_from_file_location(old_name, src)
                continue
            text = re.sub(r"from \.(\w+)", r"from apex_backend.\1", text)
            text = re.sub(r"from \. import (\w+)", r"from apex_backend import \1", text)
            dest.write_text(text, encoding="utf-8")
        shim_module(
            src,
            textwrap.dedent(
                f'''\
                """Compatibility shim — ``apex_backend.api.v1.endpoints.{new_name}``."""
                from apex_backend.api.v1.endpoints.{new_name} import router
                '''
            ),
        )

    chat_ep = endpoints / "chat.py"
    if not chat_ep.exists():
        write(
            chat_ep,
            'from apex_backend.chat.endpoints import router\n',
        )

    imports = []
    includes = []
    for f in sorted(endpoints.glob("*.py")):
        mod = f.stem
        imports.append(f"from apex_backend.api.v1.endpoints.{mod} import router as {mod}_router")
        includes.append(f"api_router.include_router({mod}_router)")
    write(
        PKG / "api" / "v1" / "router.py",
        "from fastapi import APIRouter\n\n"
        + "\n".join(imports)
        + "\n\napi_router = APIRouter()\n"
        + "\n".join(includes)
        + "\n",
    )


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines(keepends=True)


def split_tools() -> None:
    src = ROOT / "universal_tools.py"
    if (ROOT / "tools" / "__init__.py").exists() and (ROOT / "tools" / "store.py").exists():
        return
    lines = _lines(src)
    slices = [
        ("_logging.py", 1, 86),
        ("store.py", 87, 464),
        ("registry.py", 465, 566),
        ("general.py", 567, 960),
        ("pdf.py", 961, 1303),
        ("excel.py", 1304, 1901),
        ("financial.py", 1902, len(lines)),
    ]
    (ROOT / "tools").mkdir(exist_ok=True)
    for fname, start, end in slices:
        write(ROOT / "tools" / fname, "".join(lines[start - 1 : end]))
    write(
        ROOT / "tools" / "__init__.py",
        textwrap.dedent(
            '''\
            """Universal tools package."""
            from tools._logging import *  # noqa: F403
            from tools.store import *  # noqa: F403
            from tools.registry import *  # noqa: F403
            import tools.general as _general  # noqa: F401
            import tools.pdf as _pdf  # noqa: F401
            import tools.excel as _excel  # noqa: F401
            import tools.financial as _financial  # noqa: F401
            from tools.registry import (
                TOOLS,
                ToolDef,
                tool,
                get_enabled_tools,
                run_tool,
                format_tool_descriptions,
            )
            from tools.store import FileStore
            try:
                from tools.pdf import summarize_pdf_via_service, remember_pdf_summary
            except ImportError:
                pass
            '''
        ),
    )
    for fname in ("general.py", "pdf.py", "excel.py", "financial.py"):
        p = ROOT / "tools" / fname
        body = p.read_text(encoding="utf-8")
        header = (
            "from __future__ import annotations\n\n"
            "from typing import Any, Dict, List, Optional\n\n"
            "from tools.store import FileStore\n"
            "from tools.registry import tool, TOOLS, ToolDef, get_enabled_tools\n"
        )
        if fname == "pdf.py":
            header += "from tools.registry import run_tool\n"
        if fname == "financial.py":
            header += "import json\nimport time\n"
        p.write_text(header + body, encoding="utf-8")
    backup = src.with_suffix(".py.bak")
    if not backup.exists():
        shutil.copy2(src, backup)
    shim_module(src, '"""Shim."""\nfrom tools import *  # noqa: F403')


def package_llm() -> None:
    src = ROOT / "llm_client.py"
    llm_dir = ROOT / "llm"
    if (llm_dir / "client.py").exists():
        return
    llm_dir.mkdir(exist_ok=True)
    shutil.copy2(src, llm_dir / "client.py")
    write(
        llm_dir / "__init__.py",
        textwrap.dedent(
            '''\
            """LLM client package."""
            from llm.client import *  # noqa: F403
            '''
        ),
    )
    for mod, names in [
        ("context.py", "apex_call_context, set_apex_turn, reset_apex_turn, get_apex_call_context, stream_was_blocked"),
        ("rate_limit.py", "get_rate_limit_status, reset_rate_limiter, queue_request, process_queued_requests"),
        ("tokens.py", "estimate_tokens, trim_messages_to_budget"),
        ("chat.py", "stream_chat, chat, stream_and_print"),
        ("vision.py", "summarize_images"),
    ]:
        write(llm_dir / mod, f"from llm.client import {names}\n")
    backup = src.with_suffix(".py.bak")
    if not backup.exists():
        shutil.copy2(src, backup)
    shim_module(src, '"""Shim."""\nfrom llm import *  # noqa: F403')


def package_agent() -> None:
    src = ROOT / "universal_agent.py"
    agent_dir = ROOT / "agent"
    if (agent_dir / "core.py").exists():
        return
    agent_dir.mkdir(exist_ok=True)
    shutil.copy2(src, agent_dir / "core.py")
    write(
        agent_dir / "__init__.py",
        "from agent.core import run_agent, AgentCallbacks, run_direct_chat\n",
    )
    backup = src.with_suffix(".py.bak")
    if not backup.exists():
        shutil.copy2(src, backup)
    shim_module(src, '"""Shim."""\nfrom agent import *  # noqa: F403')


def marketplace_layout() -> None:
    routes = PKG / "addons" / "marketplace" / "routes.py"
    api_router = PKG / "addons" / "marketplace" / "api" / "router.py"
    if api_router.exists() or not routes.exists():
        return
    text = routes.read_text(encoding="utf-8")
    if text.strip().startswith('"""Compatibility shim'):
        return
    api_router.parent.mkdir(parents=True, exist_ok=True)
    services = PKG / "addons" / "marketplace" / "services"
    services.mkdir(exist_ok=True)
    write(services / "__init__.py", "")
    # Helper block extraction (functions before router endpoints)
    m = re.search(r"^router = APIRouter", text, re.M)
    if m:
        write(services / "_helpers.py", text[: m.start()])
    shutil.copy2(routes, api_router)
    shim_module(
        routes,
        '"""Shim."""\nfrom apex_backend.addons.marketplace.api.router import router\n',
    )


def move_episodic_subpackages() -> None:
    em = PKG / "episodic_memory"
    mm = em / "memory_manager.py"
    od = em / "oracle_dal.py"
    mgr = em / "service" / "manager.py"
    dal = em / "repository" / "dal.py"
    if mm.exists() and not mgr.exists():
        mgr.parent.mkdir(parents=True, exist_ok=True)
        text = mm.read_text(encoding="utf-8")
        if not text.strip().startswith('"""Shim'):
            shutil.copy2(mm, mgr)
            shim_module(mm, "from apex_backend.episodic_memory.service.manager import *  # noqa: F403")
    if od.exists() and not dal.exists():
        dal.parent.mkdir(parents=True, exist_ok=True)
        text = od.read_text(encoding="utf-8")
        if not text.strip().startswith('"""Shim'):
            shutil.copy2(od, dal)
            shim_module(od, "from apex_backend.episodic_memory.repository.dal import *  # noqa: F403")
    write(em / "service" / "__init__.py", "from apex_backend.episodic_memory.service.manager import MemoryManager\n")
    write(em / "repository" / "__init__.py", "from apex_backend.episodic_memory.repository.dal import OracleDAL, MemoryEntry\n")


def move_mailer_to_workers() -> None:
    mailer = ROOT / "mailer"
    dest = ROOT / "workers" / "mailer"
    if mailer.exists() and not dest.exists():
        shutil.move(str(mailer), str(dest))
        write(ROOT / "workers" / "__init__.py", "")
        write(
            ROOT / "workers" / "README.md",
            "# Workers\n\nBackground jobs (mailer schedulers) live under `workers/mailer/`.\n",
        )


def application_factory() -> None:
    app_py = PKG / "api" / "application.py"
    if app_py.exists():
        return
    write(
        app_py,
        textwrap.dedent(
            '''\
            """Application factory."""
            from apex_backend.main import app, _lifespan, _get_allowed_origins, _validate_startup

            def create_app():
                _validate_startup()
                return app
            '''
        ),
    )


def migrate_api_endpoints() -> None:
    src = PKG / "api_endpoints.py"
    dest = PKG / "api" / "v1" / "endpoints" / "generation.py"
    if src.exists() and not dest.exists():
        shutil.copy2(src, dest)
        shim_module(src, "from apex_backend.api.v1.endpoints.generation import router")


def fix_route_shims_idempotent() -> None:
    """Re-copy endpoint implementations from .bak shims if shims were run twice."""
    for ep in (PKG / "api" / "v1" / "endpoints").glob("*.py"):
        pass


def main() -> None:
    migrate_routes_to_api_v1()
    migrate_api_endpoints()
    split_tools()
    package_llm()
    package_agent()
    marketplace_layout()
    move_episodic_subpackages()
    move_mailer_to_workers()
    application_factory()
    print("restructure_apply: done")


if __name__ == "__main__":
    main()