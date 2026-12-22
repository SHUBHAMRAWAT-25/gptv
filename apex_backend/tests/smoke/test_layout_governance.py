"""Layout governance: shims at Python root + no legacy imports in package."""

from __future__ import annotations

import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[2] / "app"
ROOT = PKG.parent

LEGACY_IMPORT = re.compile(
    r"^\s*(?:from|import) (apex_ppt|code_generation_policy|code_parsers|llm_client|guardrail_blocks|file_parsers|pdf_tools|ppt_design|universal_tools|universal_agent|mom_orchestrator|research_orchestrator|ppt_orchestrator|env_bootstrap)\b",
    re.MULTILINE,
)



def test_repo_root_has_no_loose_python_modules():
    loose = list(ROOT.glob("*.py"))
    assert not loose, "move modules into app/: " + ", ".join(p.name for p in loose)


def test_compat_forwarding_layer_is_gone():
    assert not (PKG / "compat").exists(), "app/compat/ was removed in refactor step 5"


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
    from app.shared.paths import pptx_templates_dir, resources_dir

    assert resources_dir().is_dir()
    tpl = pptx_templates_dir()
    assert tpl.is_dir()
    assert (tpl / "design.json").is_file()


def test_phase_c_shims_reexport():
    from app.core.logging.structured_logging import get_logger
    from app.core.logging.structured_logging import get_logger as canonical

    assert get_logger is canonical
    from app.shared import redis_store
    from app.shared.redis_store import save_conversation

    assert callable(save_conversation)