#!/usr/bin/env python3
"""Fast import smoke test — no network, minimal env."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_compat = ROOT / "src" / "apex_backend" / "compat"
if _compat.is_dir() and str(_compat) not in sys.path:
    sys.path.insert(0, str(_compat))

os.environ.setdefault("APEX_JWT_AUTH_ENABLED", "0")
os.environ.setdefault("FEEDBACK_DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("APEX_SILENCE_SHIM_WARNINGS", "1")

from apex_backend.config.env_bootstrap import load_monorepo_env  # noqa: E402

load_monorepo_env(str(ROOT))

import compileall  # noqa: E402

MODULES = [
    "apex_backend.core.logging.structured_logging",
    "apex_backend.config.settings",
    "apex_backend.core.middleware",
    "apex_backend.api.deps",
    "apex_backend.api.v1.router",
    "apex_backend.api.application",
    "apex_backend.chat.endpoints",
    "apex_backend.libs.tools",
    "apex_backend.libs.llm",
    "apex_backend.libs.agent",
    "apex_backend.libs.pdf",
    "apex_backend.libs.ppt",
    "apex_backend.services.orchestrators",
    "ppt_orchestrator",
    "pdf_tools",
    "universal_tools",
    "llm_client",
    "universal_agent",
]


def main() -> int:
    targets = [str(ROOT / "src" / "apex_backend")]
    for t in targets:
        if not compileall.compile_dir(t, quiet=1):
            print(f"compileall failed: {t}", file=sys.stderr)
            return 1
    for name in MODULES:
        try:
            __import__(name)
        except Exception as exc:
            print(f"FAIL {name}: {exc}", file=sys.stderr)
            return 1
        print(f"OK  {name}", flush=True)
    try:
        from apex_backend.api.application import create_app  # noqa: E402

        create_app()
    except (Exception, SystemExit) as exc:
        print(f"FAIL create_app: {exc}", file=sys.stderr)
        return 1
    print("OK  create_app()", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())