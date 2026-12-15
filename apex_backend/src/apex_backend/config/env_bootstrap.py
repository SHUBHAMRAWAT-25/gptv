"""
Single entry point for loading environment variables for APEX coding_assistant.

Default source:
  - ``coding_assistant/llm.env`` ONLY

Optional override:
  - ``APEX_ENV_FILE`` or ``MONOREPO_ENV_FILE`` can point to a custom env file.

No repo-root ``.env`` fallback is applied by this loader.
"""

from __future__ import annotations

import os
from typing import List, Optional


def monorepo_root_from_coding_assistant(coding_assistant_dir: str) -> str:
    """Return apexonM (or your monorepo root): ``coding_assistant`` → ``APEX_Backend`` → root."""
    return os.path.abspath(os.path.join(coding_assistant_dir, "..", ".."))


def _apply_env_file(path: str) -> None:
    """Parse KEY=VAL lines into os.environ (assignment overwrites)."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                os.environ[key] = val


def load_monorepo_env(coding_assistant_dir: Optional[str] = None) -> List[str]:
    """
    Load dotenv-style files into ``os.environ``.

    Returns a list of file paths that were loaded (for logging).
    """
    if coding_assistant_dir:
        base = coding_assistant_dir
    else:
        from apex_backend.libs.paths import repo_root

        base = str(repo_root())
    loaded: List[str] = []

    explicit = (
        os.environ.get("APEX_ENV_FILE")
        or os.environ.get("MONOREPO_ENV_FILE")
        or ""
    ).strip()
    if explicit:
        path = explicit if os.path.isabs(explicit) else os.path.abspath(
            os.path.join(os.getcwd(), explicit)
        )
        if os.path.isfile(path):
            _apply_env_file(path)
            loaded.append(path)
        return loaded

    legacy = os.path.join(base, "llm.env")

    if os.path.isfile(legacy):
        _apply_env_file(legacy)
        loaded.append(legacy)

    return loaded
