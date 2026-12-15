#!/usr/bin/env python3
"""Migration script to update marketplace schema for file storage.

This script modifies the database schema to make yaml_content nullable,
allowing YAML files to be stored in physical files instead of the database.
"""

import os
import sys
import logging
from pathlib import Path

# Add the apex-backend path to sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from apex_backend.addons.marketplace.database import engine, _is_oracle, _is_sqlite, init_db

_logger = logging.getLogger("marketplace.migration")
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

def migrate_oracle_schema():
    """Migrate Oracle schema to make yaml_content nullable."""
    _logger.info("Starting Oracle schema migration...")

    try:
        with engine.connect() as connection:
            # Make yaml_content nullable in agents table
            _logger.info("Making yaml_content nullable in AGENTS table...")
            connection.execute("""
                ALTER TABLE agents
                MODIFY (yaml_content NULL)
            """)
            _logger.info("✓ AGENTS.yaml_content modified to NULL")

            # Make proposed_yaml_content nullable in agent_update_requests table
            _logger.info("Making proposed_yaml_content nullable in AGENT_UPDATE_REQUESTS table...")
            connection.execute("""
                ALTER TABLE agent_update_requests
                MODIFY (proposed_yaml_content NULL)
            """)
            _logger.info("✓ AGENT_UPDATE_REQUESTS.proposed_yaml_content modified to NULL")

            connection.commit()
            _logger.info("✓ Oracle schema migration completed successfully")

    except Exception as e:
        _logger.error(f"✗ Oracle schema migration failed: {e}")
        if 'connection' in locals():
            connection.rollback()
        raise

def migrate_sqlite_schema():
    """Migrate SQLite schema to make yaml_content nullable."""
    _logger.info("Starting SQLite schema migration...")

    try:
        from sqlalchemy import text
        from apex_backend.addons.marketplace.database import Base

        # Recreate tables with nullable yaml_content
        _logger.info("Recreating tables with updated schema...")
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        _logger.info("✓ SQLite schema migration completed successfully")

    except Exception as e:
        _logger.error(f"✗ SQLite schema migration failed: {e}")
        raise

def main():
    """Main migration function."""
    _logger.info("Starting marketplace schema migration for file storage...")

    try:
        if _is_oracle:
            _logger.info("Detected Oracle database")
            migrate_oracle_schema()
        elif _is_sqlite:
            _logger.info("Detected SQLite database")
            migrate_sqlite_schema()
        else:
            _logger.warning("Unknown database type - skipping migration")

        _logger.info("Migration completed successfully!")

    except Exception as e:
        _logger.error(f"Migration failed: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()