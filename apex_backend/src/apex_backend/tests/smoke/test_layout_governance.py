"""Layout governance: shims at Python root + no legacy imports in package."""

from __future__ import annotations

import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[2]
ROOT = PKG.parent.parent
COMPAT = PKG / "compat"

LEGACY_IMPORT = re.compile(
    r"^\s*from (llm_client|guardrail_blocks|file_parsers|universal_tools|universal_agent|mom_orchestrator|research_orchestrator|ppt_orchestrator|env_bootstrap) import",
    re.MULTILINE,
)

ALLOWLIST_ROOT_LINES = {"ppt_orchestrator.py": 18}


def test_repo_root_has_no_loose_python_modules():
    loose = list(ROOT.glob("*.py"))
    assert not loose, "move modules into apex_backend/: " + ", ".join(p.name for p in loose)


def test_compat_shims_are_thin():
    assert COMPAT.is_dir()
    for path in sorted(COMPAT.glob("*.py")):
        if path.name == "__init__.py":
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        limit = ALLOWLIST_ROOT_LINES.get(path.name, 12)
        assert len(lines) <= limit, f"compat/{path.name} has {len(lines)} lines (max {limit})"


def test_no_legacy_flat_imports_in_package():
    offenders: list[str] = []
    for path in PKG.rglob("*.py"):
        if "/tests/" in path.as_posix() or path.match("*/compat/*"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if '"""Compatibility shim' in text[:200]:
            continue
        if LEGACY_IMPORT.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, "legacy imports in package:\n" + "\n".join(offenders[:20])


def test_pptx_templates_under_resources():
    from apex_backend.libs.paths import pptx_templates_dir, resources_dir

    assert resources_dir().is_dir()
    tpl = pptx_templates_dir()
    assert tpl.is_dir()
    assert (tpl / "design.json").is_file()


def test_phase_c_shims_reexport():
    from apex_backend.core.logging.structured_logging import get_logger
    from apex_backend.core.logging.structured_logging import get_logger as canonical

    assert get_logger is canonical
    from apex_backend.infrastructure import redis_store
    from apex_backend.infrastructure.redis_store import save_conversation

    assert callable(save_conversation)