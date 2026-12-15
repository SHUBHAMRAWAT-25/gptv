#!/usr/bin/env python3
"""Idempotent PPT/PDF/orchestrator layout fixups (see ARCHITECTURE.md)."""

from __future__ import annotations

import shutil
from pathlib import Path

from apex_backend.scripts._repo_root import repo_root_from_here

ROOT = repo_root_from_here(__file__)
PKG = ROOT / "apex_backend"

SHIM = '''"""Compatibility shim — see ARCHITECTURE.md."""
{body}
'''

ORCH = {
    "ppt_orchestrator.py": "apex_backend.services.orchestrators.ppt",
    "mom_orchestrator.py": "apex_backend.services.orchestrators.mom",
    "research_orchestrator.py": "apex_backend.services.orchestrators.research",
}

PDF_PPT_SHIMS = {
    "pdf_tools.py": "from apex_backend.libs.pdf.tools import *  # noqa: F403\n",
    "ppt_design.py": "from apex_backend.libs.ppt.design import *  # noqa: F403\n",
}


def _write_shim(path: Path, body: str) -> None:
    text = SHIM.format(body=body)
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return
    path.write_text(text, encoding="utf-8")


def main() -> None:
    for name, mod in ORCH.items():
        _write_shim(ROOT / name, f"from {mod} import *  # noqa: F403\n")
        inner = PKG / name
        if inner.is_file():
            _write_shim(inner, f"from {mod} import *  # noqa: F403\n")

    for name, body in PDF_PPT_SHIMS.items():
        _write_shim(ROOT / name, body)
        inner = PKG / name
        if inner.is_file():
            _write_shim(inner, body)

    gen_inner = PKG / "pdf_generation_service.py"
    _write_shim(
        gen_inner,
        "from apex_backend.libs.pdf.generation import generate_pdf_from_markdown\n\n"
        '__all__ = ["generate_pdf_from_markdown"]\n',
    )

    lib_pdf = PKG / "libs" / "pdf"
    lib_pdf.mkdir(parents=True, exist_ok=True)
    tools_src = PKG / "libs" / "pdf_tools.py"
    if tools_src.is_file() and not (lib_pdf / "tools.py").is_file():
        shutil.move(str(tools_src), str(lib_pdf / "tools.py"))

    lib_ppt = PKG / "libs" / "ppt"
    lib_ppt.mkdir(parents=True, exist_ok=True)
    design_src = PKG / "libs" / "ppt_design.py"
    if design_src.is_file() and not (lib_ppt / "design.py").is_file():
        shutil.move(str(design_src), str(lib_ppt / "design.py"))

    gen_canon = lib_pdf / "generation.py"
    if not gen_canon.is_file() and (ROOT / "pdf_generation_service.py").is_file():
        shutil.copy2(ROOT / "pdf_generation_service.py", gen_canon)

    for bad in ROOT.glob("*.py.py"):
        bad.unlink(missing_ok=True)

    print("restructure_ppt_pdf: OK")


if __name__ == "__main__":
    main()