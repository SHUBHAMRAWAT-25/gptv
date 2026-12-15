#!/usr/bin/env python3
"""Write OpenAPI schema snapshot for contract tests."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from apex_backend.scripts._repo_root import repo_root_from_here

ROOT = repo_root_from_here(__file__)
sys.path.insert(0, str(ROOT))

os.environ.setdefault("APEX_JWT_AUTH_ENABLED", "0")
os.environ.setdefault("FEEDBACK_DATABASE_URL", "sqlite:///:memory:")

from apex_backend.config.env_bootstrap import load_monorepo_env  # noqa: E402

load_monorepo_env(str(ROOT))

from apex_backend.main import app  # noqa: E402

OUT = ROOT / "src" / "apex_backend" / "tests" / "contract" / "openapi.json"


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    schema = app.openapi()
    OUT.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(schema.get('paths', {}))} paths)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())