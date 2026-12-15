#!/usr/bin/env python3
"""Script to migrate existing audit logs from files to database."""

import sys
import os

# Add the apex_backend directory to the path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from apex_backend.addons.marketplace.database import migrate_audit_logs_to_db

if __name__ == "__main__":
    print("Starting audit log migration to database...")
    try:
        migrate_audit_logs_to_db()
        print("Migration completed successfully!")
    except Exception as e:
        print(f"Migration failed: {e}")
        sys.exit(1)