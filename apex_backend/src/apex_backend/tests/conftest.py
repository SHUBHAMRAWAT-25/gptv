"""Pytest path setup."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
_compat = SRC / "apex_backend" / "compat"
if _compat.is_dir() and str(_compat) not in sys.path:
    sys.path.insert(0, str(_compat))