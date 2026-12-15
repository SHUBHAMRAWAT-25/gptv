"""Create marketplace tables + seed default superadmin (uses MARKETPLACE_DATABASE_URL).

Run from ``coding_assistant`` (same as the FastAPI app):

  cd coding_assistant
  python scripts/init_marketplace_schema.py

Loads repo-root ``.env`` / ``llm.env`` via ``env_bootstrap`` so ``MARKETPLACE_DATABASE_URL``
(Oracle, Postgres, or SQLite) is applied before SQLAlchemy builds the engine.

Use this when you want to initialize schema without starting the full API, or to
confirm Oracle connectivity from the command line after wiring DBeaver.
"""

from __future__ import annotations

import os
import sys


def main() -> int:
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if base not in sys.path:
        sys.path.insert(0, base)

    from apex_backend.config.env_bootstrap import load_monorepo_env

    loaded = load_monorepo_env(base)
    print("env loaded:", loaded or "(none)")

    from apex_backend.addons.marketplace.database import DATABASE_URL, init_db

    print("MARKETPLACE_DATABASE_URL / DATABASE_URL effective URL (password hidden):")
    if "@" in DATABASE_URL:
        head, tail = DATABASE_URL.split("@", 1)
        userpart = head.split("//", 1)[-1] if "//" in head else head
        user = userpart.split(":", 1)[0] if ":" in userpart else userpart
        print(f"  {DATABASE_URL.split('//', 1)[0]}//{user}:***@{tail}")
    else:
        print(f"  {DATABASE_URL}")

    url_lower = DATABASE_URL.lower()
    if "your_user" in url_lower or "your_password" in url_lower:
        print()
        print(
            "ERROR: MARKETPLACE_DATABASE_URL still contains the placeholder "
            "YOUR_USER or YOUR_PASSWORD. Edit repo-root .env and use real credentials."
        )
        print(
            "  Docker gvenzl/oracle-xe: often SYSTEM / password from ORACLE_PASSWORD, "
            "service_name=XEPDB1. Password with @ must be URL-encoded (%40)."
        )
        return 1

    init_db()
    print("init_db() finished (see logs above for errors).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
