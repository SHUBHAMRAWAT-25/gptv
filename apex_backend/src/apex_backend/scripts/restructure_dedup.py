#!/usr/bin/env python3
"""Remove duplicate modules and junk; leave canonical code + shims."""

from __future__ import annotations

import shutil
from pathlib import Path

from apex_backend.scripts._repo_root import repo_root_from_here

ROOT = repo_root_from_here(__file__)
PKG = ROOT / "apex_backend"

ROOT_SHIMS = {
    "env_bootstrap.py": "from apex_backend.config.env_bootstrap import *  # noqa: F403\n",
    "guardrail_blocks.py": "from apex_backend.core.guardrail_blocks import *  # noqa: F403\n",
    "code_generation_policy.py": "from apex_backend.core.code_generation_policy import *  # noqa: F403\n",
    "file_parsers.py": "from apex_backend.libs.file_parsers import *  # noqa: F403\n",
    "code_parsers.py": "from apex_backend.libs.code_parsers import *  # noqa: F403\n",
}

PKG_SHIMS = {
    "file_parsers.py": "from apex_backend.libs.file_parsers import *  # noqa: F403\n",
    "code_parsers.py": "from apex_backend.libs.code_parsers import *  # noqa: F403\n",
    "marketplace_oracle_setup.py": "from apex_backend.scripts.ops.marketplace_oracle_setup import *  # noqa: F403\n",
    "apex_stack_check.py": "from apex_backend.scripts.ops.apex_stack_check import *  # noqa: F403\n",
    "apex_deploy_check.py": "from apex_backend.scripts.ops.apex_deploy_check import *  # noqa: F403\n",
    "rate_limit_proxy.py": "from apex_backend.scripts.ops.rate_limit_proxy import *  # noqa: F403\n",
    "run_sql_script.py": "from apex_backend.scripts.ops.run_sql_script import *  # noqa: F403\n",
    "migrate_audit_logs.py": "from apex_backend.scripts.ops.migrate_audit_logs import *  # noqa: F403\n",
}

DELETE_PATHS = [
    ROOT / "_archive",
    PKG / "pptx_templates",
    ROOT / "test_output.txt",
    ROOT / "ppt_test_output",
    PKG / "test_7_and_30_slides.py",
    PKG / "test_llm_chat.py",
    PKG / "test_ppt_integration.py",
    PKG / "test_ppt_creator_phase1.py",
    PKG / "generate_samples.py",
    PKG / "splitter_email_example.py",
    PKG / "apex_simple_agent.py",
]


def write_shim(path: Path, body: str, doc: str) -> None:
    text = f'"""Compatibility shim — {doc}"""\n\n{body}'
    path.write_text(text, encoding="utf-8")


def main() -> None:
    compat = PKG / "compat"
    compat.mkdir(parents=True, exist_ok=True)
    for name, body in ROOT_SHIMS.items():
        write_shim(compat / name, body, f"see `apex_backend` package ({body.split()[1]})")

    for name, body in PKG_SHIMS.items():
        write_shim(PKG / name, body, f"see canonical module ({body.split()[1]})")

    for p in DELETE_PATHS:
        if not p.exists():
            continue
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()

    print("restructure_dedup: done")


if __name__ == "__main__":
    main()