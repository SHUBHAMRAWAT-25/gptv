#!/usr/bin/env python3
"""Oracle-specific migration script to make yaml_content nullable.

This script alters the Oracle database to make yaml_content nullable,
which is required for the new file storage implementation.
"""

import os
import sys
import logging
from pathlib import Path

# Add the apex-backend path to sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from apex_backend.addons.marketplace.database import engine, _is_oracle

_logger = logging.getLogger("oracle.migration")
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

def migrate_oracle():
    """Migrate Oracle database to make yaml_content nullable."""
    if not _is_oracle:
        _logger.warning("This script is for Oracle databases only")
        return

    _logger.info("Starting Oracle migration to make yaml_content nullable...")

    try:
        with engine.connect() as connection:
            # Step 1: Make yaml_content nullable in agents table
            _logger.info("Altering AGENTS table...")
            connection.execute("""
                ALTER TABLE agents
                MODIFY (yaml_content NULL)
            """)
            _logger.info("✓ AGENTS.yaml_content modified to NULL")

            # Step 2: Make proposed_yaml_content nullable in agent_update_requests table
            _logger.info("Altering AGENT_UPDATE_REQUESTS table...")
            connection.execute("""
                ALTER TABLE agent_update_requests
                MODIFY (proposed_yaml_content NULL)
            """)
            _logger.info("✓ AGENT_UPDATE_REQUESTS.proposed_yaml_content modified to NULL")

            connection.commit()
            _logger.info("✓ Oracle migration completed successfully")

    except Exception as e:
        _logger.error(f"✗ Oracle migration failed: {e}")
        if 'connection' in locals():
            connection.rollback()
        raise

if __name__ == "__main__":
    try:
        migrate_oracle()
        _logger.info("Migration completed successfully!")
    except Exception as e:
        _logger.error(f"Migration failed: {e}")
        sys.exit(1)