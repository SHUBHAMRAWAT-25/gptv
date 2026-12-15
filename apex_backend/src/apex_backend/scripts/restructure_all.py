#!/usr/bin/env python3
"""Run all idempotent layout scripts in order (CI / fresh clone)."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

_repo = Path(__file__).resolve().parents[3]
if str(_repo) not in sys.path:
    sys.path.insert(0, str(_repo))

from apex_backend.scripts._repo_root import repo_root_from_here

SCRIPTS_DIR = Path(__file__).resolve().parent
SCRIPTS = [
    "restructure_src_layout.py",
    "restructure_consolidate.py",
    "restructure_root_modules.py",
    "restructure_ppt_pdf.py",
    "restructure_dedup.py",
    "restructure_phase_bc.py",
    "restructure_phase_de.py",
]


def main() -> int:
    for name in SCRIPTS:
        path = SCRIPTS_DIR / name
        if not path.is_file():
            print(f"skip missing {name}", file=sys.stderr)
            continue
        print(f"==> {name}", flush=True)
        runpy.run_path(str(path), run_name="__main__")
    print("restructure_all: done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())