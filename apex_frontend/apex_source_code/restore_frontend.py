#!/usr/bin/env python3
"""Restore nseapex-frontend files from email-safe .txt names to original names.

Does not change file contents. Only renames:

    next.config-js.txt  -> next.config.js
    pdf.min-mjs.txt     -> pdf.min.mjs
    download-fonts-sh.txt -> download-fonts.sh
    prepare-for-linux-deployment-bat.txt -> prepare-for-linux-deployment.bat

Usage (after unzip):

    python restore_frontend.py
    python restore_frontend.py /path/to/nseapex-frontend
    python restore_frontend.py --dry-run
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Longer tags first so "-mjs.txt" is not treated as "-js.txt"
RESTORE_TAGS = ("mjs", "cjs", "jsx", "ps1", "bat", "cmd", "sh", "js")

SKIP_DIRS = {".git", ".next", "node_modules", "__pycache__", "sendlater"}

# Older zip naming (plain .txt, no -js/-sh tag)
LEGACY_NAMES = {
    "next.config.txt": "next.config.js",
    "postcss.config.txt": "postcss.config.js",
    "middleware.file-upload.txt": "middleware.file-upload.js",
    "server.txt": "server.js",
    "ecosystem.config.txt": "ecosystem.config.js",
    "pdf-worker.txt": "pdf-worker.js",
    "run-tests.txt": "run-tests.js",
    "verify-dependencies.txt": "verify-dependencies.js",
}


def restored_name(filename: str) -> str | None:
    lower = filename.lower()
    for tag in RESTORE_TAGS:
        suffix = f"-{tag}.txt"
        if lower.endswith(suffix):
            return filename[: -len(suffix)] + f".{tag}"
    legacy = LEGACY_NAMES.get(filename) or LEGACY_NAMES.get(lower)
    return legacy


def iter_files(root: Path):
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        yield path


def restore(root: Path, dry_run: bool) -> int:
    renamed = 0
    skipped = 0
    for src in iter_files(root):
        new_name = restored_name(src.name)
        if not new_name or new_name == src.name:
            continue
        dest = src.with_name(new_name)
        if dest.exists() and dest.resolve() != src.resolve():
            print(f"SKIP (already exists): {dest.relative_to(root)}")
            skipped += 1
            continue
        print(f"{src.relative_to(root)}  ->  {dest.relative_to(root)}")
        if not dry_run:
            src.rename(dest)
        renamed += 1
    return renamed if not skipped else 2


def default_root() -> Path:
    here = Path.cwd()
    if (here / "package.json").exists() and (here / "app").exists():
        return here
    nested = here / "nseapex-frontend"
    if nested.is_dir():
        return nested
    script_dir = Path(__file__).resolve().parent
    if (script_dir / "package.json").exists() and (script_dir / "app").exists():
        return script_dir
    nested2 = script_dir / "nseapex-frontend"
    if nested2.is_dir():
        return nested2
    return here


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Rename email-safe .txt files back to .js/.mjs/.sh/.bat"
    )
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        help="Unzipped project folder (default: current dir or ./nseapex-frontend)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print renames only; do not change files",
    )
    args = parser.parse_args()
    root = (args.root or default_root()).resolve()
    if not root.is_dir():
        print(f"Folder not found: {root}", file=sys.stderr)
        return 1

    print(f"{'DRY RUN ' if args.dry_run else ''}Restoring in: {root}")
    result = restore(root, args.dry_run)
    if args.dry_run:
        print("Dry run complete. Run without --dry-run to apply.")
    else:
        print("Done. File contents were not changed.")
    return 0 if result != 2 else 2


if __name__ == "__main__":
    raise SystemExit(main())
