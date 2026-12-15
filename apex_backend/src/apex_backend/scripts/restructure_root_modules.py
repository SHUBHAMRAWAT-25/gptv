#!/usr/bin/env python3
"""Move Python-root modules into apex_backend package; leave root shims."""

from __future__ import annotations

import re
import shutil
import textwrap
from pathlib import Path

from apex_backend.scripts._repo_root import repo_root_from_here

ROOT = repo_root_from_here(__file__)
PKG = ROOT / "apex_backend"
LIBS = PKG / "libs"
SERVICES = PKG / "services" / "orchestrators"
OPS = ROOT / "scripts" / "ops"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def root_shim(name: str, import_line: str, all_names: str = "") -> None:
    body = f'"""Compatibility shim — use `{import_line}`."""\n\n{import_line}\n'
    if all_names:
        body += f"\n__all__ = {all_names!r}\n"
    write(ROOT / f"{name}.py", body)


def move_pkg(src: Path, dest: Path, pkg_import_prefix: str) -> None:
    if not src.exists() or dest.exists():
        return
    shutil.move(str(src), str(dest))
    if not (dest / "__init__.py").exists():
        write(dest / "__init__.py", f'"""{dest.name} library."""\n')
    for py in dest.rglob("*.py"):
        if py.name == "__init__.py":
            continue
        text = py.read_text(encoding="utf-8")
        text = text.replace("from tools.", f"from {pkg_import_prefix}.")
        text = text.replace("import tools.", f"import {pkg_import_prefix}.")
        py.write_text(text, encoding="utf-8")


def fix_tools_init() -> None:
    init = LIBS / "tools" / "__init__.py"
    if not init.exists():
        return
    write(
        init,
        textwrap.dedent(
            '''\
            """Universal tools (in-package)."""
            from apex_backend.libs.tools._logging import *  # noqa: F403
            from apex_backend.libs.tools.store import *  # noqa: F403
            from apex_backend.libs.tools.registry import *  # noqa: F403
            import apex_backend.libs.tools.general as _general  # noqa: F401
            import apex_backend.libs.tools.pdf as _pdf  # noqa: F401
            import apex_backend.libs.tools.excel as _excel  # noqa: F401
            import apex_backend.libs.tools.financial as _financial  # noqa: F401
            from apex_backend.libs.tools.registry import (
                TOOLS,
                ToolDef,
                tool,
                get_enabled_tools,
                run_tool,
                format_tool_descriptions,
                FileStore,
            )
            try:
                from apex_backend.libs.tools.pdf import summarize_pdf_via_service, remember_pdf_summary
            except ImportError:
                pass
            '''
        ),
    )
    for fname in ("general.py", "pdf.py", "excel.py", "financial.py", "registry.py"):
        p = LIBS / "tools" / fname
        if not p.exists():
            continue
        t = p.read_text(encoding="utf-8")
        t = re.sub(r"from tools\.", "from apex_backend.libs.tools.", t)
        t = re.sub(
            r"from apex_backend\.libs\.tools\.store import",
            "from apex_backend.libs.tools.store import",
            t,
        )
        if "from apex_backend.libs.tools.store" not in t and "FileStore" in t and fname != "store.py":
            header = (
                "from __future__ import annotations\n\n"
                "from typing import Any, Dict, List, Optional\n\n"
                "from apex_backend.libs.tools.store import FileStore\n"
                "from apex_backend.libs.tools.registry import tool, TOOLS, ToolDef, get_enabled_tools\n"
            )
            if fname == "pdf.py":
                header += "from apex_backend.libs.tools.registry import run_tool\n"
            if fname == "financial.py":
                header += "import json\nimport time\n"
            if not t.startswith("from __future__"):
                t = header + t
        p.write_text(t, encoding="utf-8")


def fix_llm_package() -> None:
    init = LIBS / "llm" / "__init__.py"
    client = LIBS / "llm" / "client.py"
    if not client.exists():
        return
    t = client.read_text(encoding="utf-8")
    t = t.replace(
        "from apex_backend.config.env_bootstrap import load_monorepo_env",
        "from apex_backend.config.env_bootstrap import load_monorepo_env",
    )
    client.write_text(t, encoding="utf-8")
    if init.exists():
        write(
            init,
            '"""LLM client (in-package)."""\nfrom apex_backend.libs.llm.client import *  # noqa: F403\n',
        )
    for sub in ("context.py", "rate_limit.py", "tokens.py", "chat.py", "vision.py"):
        p = LIBS / "llm" / sub
        if p.exists():
            names = {
                "context.py": "apex_call_context, set_apex_turn, reset_apex_turn, get_apex_call_context, stream_was_blocked",
                "rate_limit.py": "get_rate_limit_status, reset_rate_limiter, queue_request, process_queued_requests",
                "tokens.py": "estimate_tokens, trim_messages_to_budget",
                "chat.py": "stream_chat, chat, stream_and_print",
                "vision.py": "summarize_images",
            }[sub]
            write(p, f"from apex_backend.libs.llm.client import {names}\n")


def fix_agent_package() -> None:
    core = LIBS / "agent" / "core.py"
    if not core.exists():
        return
    t = core.read_text(encoding="utf-8")
    t = t.replace("from universal_tools import", "from apex_backend.libs.tools import")
    t = t.replace("from llm_client import", "from apex_backend.libs.llm import")
    t = t.replace("from guardrail_blocks import", "from apex_backend.core.guardrail_blocks import")
    core.write_text(t, encoding="utf-8")
    write(
        LIBS / "agent" / "__init__.py",
        "from apex_backend.libs.agent.core import run_agent, AgentCallbacks, run_direct_chat\n",
    )


def move_module(src_name: str, dest: Path, shim_import: str) -> None:
    src = ROOT / src_name
    if not src.exists() or dest.exists():
        return
    if src.read_text(encoding="utf-8").strip().startswith('"""Compatibility shim'):
        return
    shutil.copy2(src, dest)
    root_shim(src_name, shim_import)


def main() -> None:
    write(LIBS / "__init__.py", '"""Shared libraries (tools, llm, agent, ppt, parsers)."""\n')
    write(SERVICES / "__init__.py", '"""Long-running orchestration services."""\n')

    move_pkg(ROOT / "tools", LIBS / "tools", "apex_backend.libs.tools")
    move_pkg(ROOT / "llm", LIBS / "llm", "apex_backend.libs.llm")
    move_pkg(ROOT / "agent", LIBS / "agent", "apex_backend.libs.agent")
    if (ROOT / "apex_ppt").exists() and not (LIBS / "apex_ppt").exists():
        shutil.move(str(ROOT / "apex_ppt"), str(LIBS / "apex_ppt"))
        write(
            ROOT / "apex_ppt" / "__init__.py",
            '"""Shim — PPT library lives in apex_backend.libs.apex_ppt."""\n'
            "from apex_backend.libs.apex_ppt import *  # noqa: F403\n",
        )
        # Ensure package import works for `import apex_ppt.pipeline`
        import shutil as sh

        for item in list((LIBS / "apex_ppt").iterdir()):
            if item.is_file() and item.suffix == ".py":
                shim_py = ROOT / "apex_ppt" / item.name
                if not shim_py.exists():
                    mod = item.stem
                    write(
                        shim_py,
                        f"from apex_backend.libs.apex_ppt.{mod} import *  # noqa: F403\n",
                    )

    fix_tools_init()
    fix_llm_package()
    fix_agent_package()

    move_module(
        "env_bootstrap.py",
        PKG / "config" / "env_bootstrap.py",
        "from apex_backend.config.env_bootstrap import *  # noqa: F403",
    )
    move_module(
        "guardrail_blocks.py",
        PKG / "core" / "guardrail_blocks.py",
        "from apex_backend.core.guardrail_blocks import *  # noqa: F403",
    )
    move_module(
        "code_generation_policy.py",
        PKG / "core" / "code_generation_policy.py",
        "from apex_backend.core.code_generation_policy import *  # noqa: F403",
    )
    for name in ("code_parsers.py", "file_parsers.py", "pdf_tools.py", "ppt_design.py"):
        move_module(
            name,
            LIBS / name,
            f"from apex_backend.libs.{name[:-3]} import *  # noqa: F403",
        )

    for name, mod in [
        ("mom_orchestrator.py", "mom.py"),
        ("research_orchestrator.py", "research.py"),
        ("ppt_orchestrator.py", "ppt.py"),
    ]:
        src = ROOT / name
        dest = SERVICES / mod
        if src.exists() and not dest.exists():
            if not src.read_text(encoding="utf-8").strip().startswith('"""Compatibility shim'):
                shutil.copy2(src, dest)
                root_shim(name, f"from apex_backend.services.orchestrators.{mod[:-3]} import *  # noqa: F403")

    OPS.mkdir(parents=True, exist_ok=True)
    for name in (
        "apex_stack_check.py",
        "apex_deploy_check.py",
        "marketplace_oracle_setup.py",
        "migrate_audit_logs.py",
        "run_sql_script.py",
        "rate_limit_proxy.py",
    ):
        src = ROOT / name
        dest = OPS / name
        if src.exists() and not dest.exists():
            if not src.read_text(encoding="utf-8").strip().startswith('"""Compatibility shim'):
                shutil.move(str(src), str(dest))
                write(
                    ROOT / name,
                    f'"""Shim — moved to scripts/ops/{name}."""\n'
                    f"from scripts.ops.{name[:-3]} import *  # noqa: F403\n",
                )

    root_shim("universal_tools.py", "from apex_backend.libs.tools import *  # noqa: F403")
    root_shim("llm_client.py", "from apex_backend.libs.llm import *  # noqa: F403")
    root_shim("universal_agent.py", "from apex_backend.libs.agent import *  # noqa: F403")

    write(
        PKG / "code_generation_policy.py",
        "from apex_backend.core.code_generation_policy import *  # noqa: F403\n",
    )
    write(
        PKG / "code_parsers.py",
        "from apex_backend.libs.code_parsers import *  # noqa: F403\n",
    )
    write(
        PKG / "universal_tools.py",
        "from apex_backend.libs.tools import *  # noqa: F403\n",
    )
    write(
        PKG / "universal_agent.py",
        "from apex_backend.libs.agent import *  # noqa: F403\n",
    )

    main = PKG / "main.py"
    if main.exists():
        t = main.read_text(encoding="utf-8")
        t = t.replace(
            "from apex_backend.config.env_bootstrap import (",
            "from apex_backend.config.env_bootstrap import (",
        )
        main.write_text(t, encoding="utf-8")

    print("restructure_root_modules: done")


if __name__ == "__main__":
    main()