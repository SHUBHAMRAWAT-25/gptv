#!/usr/bin/env python3
"""Move Python-root shims and sibling dirs into the ``apex_backend`` package."""

from __future__ import annotations

import shutil
from pathlib import Path

def _repo_root(file: Path) -> Path:
    return file.parents[2] if (file.parent.parent / "main.py").is_file() else file.parents[1]


ROOT = _repo_root(Path(__file__))
PKG = ROOT / "apex_backend"
COMPAT = PKG / "compat"
ROOT_SHIM_NAMES = [
    "universal_tools.py",
    "llm_client.py",
    "universal_agent.py",
    "env_bootstrap.py",
    "guardrail_blocks.py",
    "code_generation_policy.py",
    "file_parsers.py",
    "code_parsers.py",
    "pdf_tools.py",
    "ppt_design.py",
    "mom_orchestrator.py",
    "research_orchestrator.py",
    "ppt_orchestrator.py",
    "marketplace_oracle_setup.py",
    "apex_deploy_check.py",
    "apex_stack_check.py",
    "migrate_audit_logs.py",
    "rate_limit_proxy.py",
    "run_sql_script.py",
]


def move_dir(name: str) -> None:
    src = ROOT / name
    dest = PKG / name
    if not src.is_dir():
        return
    if src.resolve() == dest.resolve():
        return
    if dest.exists():
        for child in src.iterdir():
            target = dest / child.name
            if child.is_dir():
                if target.exists():
                    shutil.copytree(child, target, dirs_exist_ok=True)
                else:
                    shutil.move(str(child), str(target))
            else:
                shutil.move(str(child), str(target))
        shutil.rmtree(src, ignore_errors=True)
        return
    shutil.move(str(src), str(dest))


def move_root_shims() -> None:
    COMPAT.mkdir(parents=True, exist_ok=True)
    init = COMPAT / "__init__.py"
    if not init.exists():
        init.write_text(
            '"""Legacy import surface (`import llm_client` via ``compat`` on sys.path)."""\n',
            encoding="utf-8",
        )
    readme = COMPAT / "README.md"
    readme.write_text(
        "# Compatibility imports\n\n"
        "Shims for old flat names. Prefer `apex_backend.libs.*` / `apex_backend.scripts.*`.\n",
        encoding="utf-8",
    )
    for name in ROOT_SHIM_NAMES:
        src = ROOT / name
        dest = COMPAT / name
        if src.is_file():
            shutil.move(str(src), str(dest))
    apex_src = ROOT / "apex_ppt"
    apex_dest = COMPAT / "apex_ppt"
    if apex_src.is_dir() and not apex_dest.exists():
        shutil.move(str(apex_src), str(apex_dest))


def delete_junk() -> None:
    for pattern in ("*.py.bak",):
        for p in ROOT.glob(pattern):
            p.unlink(missing_ok=True)
    stub = ROOT / "pptx_templates"
    if stub.is_dir() and not any(stub.iterdir() if stub.exists() else []):
        shutil.rmtree(stub, ignore_errors=True)
    elif stub.is_dir() and len(list(stub.iterdir())) == 1 and (stub / "README.md").exists():
        shutil.rmtree(stub, ignore_errors=True)


def ensure_package_scripts_init() -> None:
    for rel in ("scripts", "scripts/ops", "workers", "resources", "tests"):
        d = PKG / rel if rel != "tests" else ROOT / "tests"
        if rel == "tests":
            dest = PKG / "tests"
            src = ROOT / "tests"
            if src.is_dir() and not dest.exists():
                shutil.move(str(src), str(dest))
            d = dest
        d.mkdir(parents=True, exist_ok=True)
        init = d / "__init__.py"
        if not init.exists():
            init.write_text(f'"""{d.name} package."""\n', encoding="utf-8")


def patch_paths_py() -> None:
    path_file = PKG / "libs" / "paths.py"
    text = path_file.read_text(encoding="utf-8")
    if "_PKG_ROOT / \"resources\"" in text:
        return
    text = text.replace(
        "def resources_dir() -> Path:\n    return repo_root() / \"resources\"",
        "def resources_dir() -> Path:\n    return _PKG_ROOT / \"resources\"",
    )
    path_file.write_text(text, encoding="utf-8")


def patch_main_sys_path() -> None:
    main = PKG / "main.py"
    text = main.read_text(encoding="utf-8")
    old = (
        "# ── Add coding_assistant/ to sys.path so that `import universal_tools` etc. work\n"
        "_THIS_DIR = os.path.dirname(os.path.abspath(__file__))\n"
        "_CODING_ASSISTANT_DIR = os.path.dirname(_THIS_DIR)\n"
        "if _CODING_ASSISTANT_DIR not in sys.path:\n"
        "    sys.path.insert(0, _CODING_ASSISTANT_DIR)\n"
    )
    new = (
        "# ── Repo root (llm.env) + compat shims for legacy flat imports\n"
        "_THIS_DIR = os.path.dirname(os.path.abspath(__file__))\n"
        "_CODING_ASSISTANT_DIR = os.path.dirname(_THIS_DIR)\n"
        "_COMPAT_DIR = os.path.join(_THIS_DIR, \"compat\")\n"
        "for _path in (_CODING_ASSISTANT_DIR, _COMPAT_DIR):\n"
        "    if _path not in sys.path:\n"
        "        sys.path.insert(0, _path)\n"
    )
    if old in text:
        text = text.replace(old, new)
        main.write_text(text, encoding="utf-8")


def main() -> None:
    move_dir("scripts")
    move_dir("workers")
    move_dir("resources")
    move_root_shims()
    ensure_package_scripts_init()
    delete_junk()
    patch_paths_py()
    patch_main_sys_path()
    print("restructure_consolidate: done")


if __name__ == "__main__":
    main()