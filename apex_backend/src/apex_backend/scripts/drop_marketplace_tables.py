"""Drop all marketplace ORM tables (uses same MARKETPLACE_DATABASE_URL as the app).

Run from ``coding_assistant``:

  cd coding_assistant
  python scripts/drop_marketplace_tables.py --yes

Requires ``--yes`` so this is not run accidentally against production.
"""

from __future__ import annotations

import argparse
import os
import sys


def main() -> int:
    p = argparse.ArgumentParser(description="Drop marketplace SQLAlchemy tables.")
    p.add_argument(
        "--yes",
        action="store_true",
        help="Confirm you intend to drop all marketplace tables in the configured database.",
    )
    args = p.parse_args()
    if not args.yes:
        print("Refusing to run without --yes (drops all marketplace tables).")
        print("  python scripts/drop_marketplace_tables.py --yes")
        return 1

    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if base not in sys.path:
        sys.path.insert(0, base)

    from apex_backend.config.env_bootstrap import load_monorepo_env

    loaded = load_monorepo_env(base)
    print("env loaded:", loaded or "(none)")

    from apex_backend.addons.marketplace.database import Base, engine, DATABASE_URL

    print("Dropping tables for:", DATABASE_URL.split("@")[-1] if "@" in DATABASE_URL else DATABASE_URL)
    Base.metadata.drop_all(bind=engine)
    print("drop_all() completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
