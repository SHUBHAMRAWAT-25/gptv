#!/usr/bin/env python3
"""Phase B import fixups + Phase C package-root moves (with shims)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from apex_backend.scripts._repo_root import repo_root_from_here

ROOT = repo_root_from_here(__file__)
PKG = ROOT / "apex_backend"

MOVES: list[tuple[str, str]] = [
    ("structured_logging.py", "core/logging/structured_logging.py"),
    ("api_logger.py", "core/logging/api_logger.py"),
    ("database_audit.py", "core/audit/database_audit.py"),
    ("audit_log.py", "core/audit/audit_log.py"),
    ("direct_db_writer.py", "core/audit/direct_db_writer.py"),
    ("redis_store.py", "infrastructure/redis_store.py"),
    ("session_manager.py", "infrastructure/session_manager.py"),
    ("splitter_email.py", "services/email/splitter_email.py"),
    ("email_utils.py", "services/email/email_utils.py"),
    ("email_env_loader.py", "services/email/email_env_loader.py"),
    ("artifact_store.py", "libs/storage/artifact_store.py"),
    ("file_generation_utils.py", "libs/storage/file_generation_utils.py"),
    ("intent_prompts.py", "libs/agent/intent_prompts.py"),
    ("sse.py", "chat/sse.py"),
]

PKG_SHIMS_ONLY: list[tuple[str, str]] = [
    ("env_bootstrap.py", "apex_backend.config.env_bootstrap"),
    ("guardrail_blocks.py", "apex_backend.core.guardrail_blocks"),
]

IMPORT_REPLACEMENTS_IN_PKG = [
    (r"\bfrom llm_client import\b", "from apex_backend.libs.llm import"),
    (r"\bfrom guardrail_blocks import\b", "from apex_backend.core.guardrail_blocks import"),
    (r"\bfrom universal_agent import\b", "from apex_backend.libs.agent import"),
    (r"\bfrom universal_tools import\b", "from apex_backend.libs.tools import"),
    (r"\bfrom file_parsers import\b", "from apex_backend.libs.file_parsers import"),
    (r"\bfrom mom_orchestrator import\b", "from apex_backend.services.orchestrators.mom import"),
    (r"\bfrom research_orchestrator import\b", "from apex_backend.services.orchestrators.research import"),
    (r"\bfrom ppt_orchestrator import\b", "from apex_backend.services.orchestrators.ppt import"),
    (
        r"^(\s*)import code_generation_policy as code_policy\b",
        r"\1from apex_backend.core import code_generation_policy as code_policy",
    ),
    (r"\bfrom env_bootstrap import\b", "from apex_backend.config.env_bootstrap import"),
]

SCRIPT_REPLACEMENTS = [
    (r"\bfrom env_bootstrap import\b", "from apex_backend.config.env_bootstrap import"),
]


def write_shim(old_path: Path, canonical_mod: str) -> None:
    text = (
        f'"""Compatibility shim — canonical: `{canonical_mod}`."""\n\n'
        f"from {canonical_mod} import *  # noqa: F403\n"
    )
    old_path.write_text(text, encoding="utf-8")


def fix_log_dirs(text: str) -> str:
    needle = 'os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")'
    if needle in text:
        text = text.replace(
            needle,
            'str(__import__("apex_backend.libs.paths", fromlist=["repo_root"]).repo_root() / "logs")',
        )
    single = 'os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs"'
    if single in text and "repo_root" not in text:
        text = text.replace(
            f"os.path.join({single})",
            'str(__import__("apex_backend.libs.paths", fromlist=["repo_root"]).repo_root() / "logs")',
        )
    return text


def ensure_init(path: Path) -> None:
    if not path.exists():
        path.write_text(f'"""{path.parent.name} package."""\n', encoding="utf-8")


def move_modules() -> None:
    for name, dest_rel in MOVES:
        src = PKG / name
        dest = PKG / dest_rel
        if not src.exists():
            continue
        if src.read_text(encoding="utf-8", errors="ignore").strip().startswith('"""Compatibility shim'):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        ensure_init(dest.parent)
        if not dest.exists():
            shutil.move(str(src), str(dest))
            text = dest.read_text(encoding="utf-8")
            text = fix_log_dirs(text)
            dest.write_text(text, encoding="utf-8")
        canonical = "apex_backend." + dest_rel.replace("/", ".").replace(".py", "")
        write_shim(PKG / name, canonical)

    for name, mod in PKG_SHIMS_ONLY:
        p = PKG / name
        if p.exists() and not p.read_text(encoding="utf-8", errors="ignore").startswith('"""Compatibility shim'):
            write_shim(p, mod)


def apply_replacements(root: Path, patterns: list[tuple[str, str]], globs: list[str]) -> int:
    n = 0
    for pattern in globs:
        for path in root.glob(pattern):
            if path.suffix != ".py":
                continue
            if "/.venv/" in str(path):
                continue
            text = path.read_text(encoding="utf-8")
            orig = text
            for regex, repl in patterns:
                text = re.sub(regex, repl, text)
            if text != orig:
                path.write_text(text, encoding="utf-8")
                n += 1
    return n


def fix_double_core_imports() -> None:
    bad = "from apex_backend.core import"
    good = "from apex_backend.core import"
    for path in PKG.rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        if bad in text:
            path.write_text(text.replace(bad, good), encoding="utf-8")


def main() -> None:
    move_modules()
    fix_double_core_imports()
    n_pkg = apply_replacements(
        PKG,
        IMPORT_REPLACEMENTS_IN_PKG,
        ["**/*.py"],
    )
    n_scripts = apply_replacements(
        ROOT / "scripts",
        SCRIPT_REPLACEMENTS,
        ["**/*.py"],
    )
  # tools/_logging path: parents[3] already points at repo root
    print(f"restructure_phase_bc: moved modules, updated {n_pkg} package files, {n_scripts} scripts")


if __name__ == "__main__":
    main()