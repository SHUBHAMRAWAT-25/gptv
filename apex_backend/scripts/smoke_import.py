#!/usr/bin/env python3
"""Fast import smoke test — no network, minimal env."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("APEX_JWT_AUTH_ENABLED", "0")
os.environ.setdefault("FEEDBACK_DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("APEX_SILENCE_SHIM_WARNINGS", "1")

from app.core.config.env_bootstrap import load_monorepo_env  # noqa: E402

load_monorepo_env(str(ROOT))

import compileall  # noqa: E402

MODULES = [
    "app.core.logging.structured_logging",
    "app.core.config.settings",
    "app.core.middleware",
    "app.api.deps",
    "app.api.router",
    "app.api.application",
    "app.features.chat.endpoints",
    "app.features.chat.tools",
    "app.shared.llm",
    "app.features.chat.agent",
    "app.shared.pdf",
    "app.features.ppt.design",
    "app.features.ppt.orchestrator",
]


def main() -> int:
    targets = [str(ROOT / "app")]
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
        from app.api.application import create_app  # noqa: E402

        create_app()
    except (Exception, SystemExit) as exc:
        print(f"FAIL create_app: {exc}", file=sys.stderr)
        return 1
    print("OK  create_app()", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())