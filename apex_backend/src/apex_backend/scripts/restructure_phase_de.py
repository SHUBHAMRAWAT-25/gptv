#!/usr/bin/env python3
"""Phase D (resources) + Phase E (root shim deprecation warnings)."""

from __future__ import annotations

import shutil
from pathlib import Path

def _repo_root(file: Path) -> Path:
    return file.parents[2] if (file.parent.parent / "main.py").is_file() else file.parents[1]


ROOT = _repo_root(Path(__file__))
PKG = ROOT / "apex_backend"
COMPAT = PKG / "compat"
RES = PKG / "resources"
CANONICAL_TEMPLATES = RES / "pptx_templates"
LEGACY_TEMPLATES = ROOT / "pptx_templates"

ROOT_SHIMS: dict[str, str] = {
    "universal_tools.py": "apex_backend.libs.tools",
    "llm_client.py": "apex_backend.libs.llm",
    "universal_agent.py": "apex_backend.libs.agent",
    "env_bootstrap.py": "apex_backend.config.env_bootstrap",
    "guardrail_blocks.py": "apex_backend.core.guardrail_blocks",
    "code_generation_policy.py": "apex_backend.core.code_generation_policy",
    "file_parsers.py": "apex_backend.libs.file_parsers",
    "code_parsers.py": "apex_backend.libs.code_parsers",
    "pdf_tools.py": "apex_backend.libs.pdf.tools",
    "ppt_design.py": "apex_backend.libs.ppt.design",
    "mom_orchestrator.py": "apex_backend.services.orchestrators.mom",
    "research_orchestrator.py": "apex_backend.services.orchestrators.research",
    "ppt_orchestrator.py": "apex_backend.services.orchestrators.ppt",
    "marketplace_oracle_setup.py": "apex_backend.scripts.ops.marketplace_oracle_setup",
    "apex_deploy_check.py": "apex_backend.scripts.ops.apex_deploy_check",
    "apex_stack_check.py": "apex_backend.scripts.ops.apex_stack_check",
    "migrate_audit_logs.py": "apex_backend.scripts.ops.migrate_audit_logs",
    "rate_limit_proxy.py": "apex_backend.scripts.ops.rate_limit_proxy",
    "run_sql_script.py": "apex_backend.scripts.ops.run_sql_script",
}


def write_root_shim(path: Path, mod: str) -> None:
    name = path.stem
    import_line = f"from {mod} import *  # noqa: F403"
    import_line = f"from {mod} import *  # noqa: F403"
    text = (
        f'"""Compatibility shim — canonical: `{mod}`."""\n\n'
        "from apex_backend.libs.compat import warn_root_shim\n\n"
        f'warn_root_shim({name!r}, "{mod}")\n'
        f"{import_line}\n"
    )
    if name == "ppt_orchestrator":
        text = (
            '"""Compatibility shim — use ``apex_backend.services.orchestrators.ppt``."""\n\n'
            "from apex_backend.libs.compat import warn_root_shim\n\n"
            'warn_root_shim("ppt_orchestrator", "apex_backend.services.orchestrators.ppt")\n'
            "from apex_backend.services.orchestrators.ppt import (  # noqa: F401\n"
            "    PptCallbacks,\n"
            "    run_ppt_generation,\n"
            ")\n\n"
            '__all__ = ["PptCallbacks", "run_ppt_generation"]\n'
        )
    path.write_text(text, encoding="utf-8")


def move_pptx_templates() -> None:
    RES.mkdir(parents=True, exist_ok=True)
    readme = RES / "README.md"
    if not readme.exists():
        readme.write_text(
            "# Runtime assets\n\n"
            "- `pptx_templates/` — PPTX masters, `design.json`, NSE assets\n\n"
            "Resolved in code via `apex_backend.libs.paths.pptx_templates_dir()`.\n",
            encoding="utf-8",
        )
    if CANONICAL_TEMPLATES.exists():
        return
    if LEGACY_TEMPLATES.is_dir():
        shutil.move(str(LEGACY_TEMPLATES), str(CANONICAL_TEMPLATES))
    else:
        CANONICAL_TEMPLATES.mkdir(parents=True, exist_ok=True)


def write_apex_ppt_shim(path: Path) -> None:
    mod = path.stem
    canon = f"apex_backend.libs.apex_ppt.{mod}" if mod != "__init__" else "apex_backend.libs.apex_ppt"
    label = f"apex_ppt.{mod}" if mod != "__init__" else "apex_ppt"
    if mod == "themes":
        path.write_text(
            '"""Shim — themes live in ``apex_backend.libs.apex_ppt.themes``."""\n\n'
            "from apex_backend.libs.compat import warn_root_shim\n\n"
            f'warn_root_shim({label!r}, "{canon}")\n'
            "from apex_backend.libs.apex_ppt.themes import (  # noqa: F401\n"
            "    DEFAULT_THEME,\n"
            "    Theme,\n"
            "    TypographySpec,\n"
            "    _THEMES,\n"
            "    all_theme_names,\n"
            "    get_theme,\n"
            ")\n",
            encoding="utf-8",
        )
        return
    path.write_text(
        f'"""Compatibility shim — canonical: `{canon}`."""\n\n'
        "from apex_backend.libs.compat import warn_root_shim\n\n"
        f'warn_root_shim({label!r}, "{canon}")\n'
        f"from {canon} import *  # noqa: F403\n",
        encoding="utf-8",
    )


def legacy_templates_readme() -> None:
    readme = RES / "README.md"
    if readme.is_file():
        return


def main() -> None:
    move_pptx_templates()
    legacy_templates_readme()
    COMPAT.mkdir(parents=True, exist_ok=True)
    for name, mod in ROOT_SHIMS.items():
        write_root_shim(COMPAT / name, mod)
    apex_dir = COMPAT / "apex_ppt"
    if apex_dir.is_dir():
        for py in sorted(apex_dir.glob("*.py")):
            write_apex_ppt_shim(py)
    print("restructure_phase_de: done")


if __name__ == "__main__":
    main()