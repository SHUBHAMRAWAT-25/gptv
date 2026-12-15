"""Oracle-specific utilities for handling IDENTITY columns and other Oracle features."""

import logging
from sqlalchemy.orm import Session
from sqlalchemy import text

_logger = logging.getLogger("apex.marketplace.oracle_utils")

def get_last_inserted_id(db: Session, table_name: str) -> int:
    """Get the last inserted ID from a table with IDENTITY column.

    This is a fallback method for Oracle IDENTITY columns when SQLAlchemy's
    automatic ID generation doesn't work properly.

    Args:
        db: Database session
        table_name: Name of the table (e.g., "AGENTS", "ADMINS")

    Returns:
        The last inserted ID

    Raises:
        RuntimeError: If no rows found in the table
    """
    try:
        result = db.execute(text(f"""
            SELECT id FROM {table_name}
            WHERE ROWNUM = 1
            ORDER BY id DESC
        """))
        row = result.fetchone()
        if row:
            return row[0]
        raise RuntimeError(f"No rows found in table {table_name}")
    except Exception as e:
        _logger.error(f"Failed to get last inserted ID from {table_name}: {e}")
        raise

def ensure_id_generated(obj, db: Session, table_name: str) -> None:
    """Ensure an object has its ID generated after insert.

    This handles the case where SQLAlchemy's flush() doesn't properly
    retrieve the ID from Oracle IDENTITY columns.

    Args:
        obj: The SQLAlchemy object that should have an ID
        db: Database session
        table_name: Name of the table

    Raises:
        RuntimeError: If ID cannot be retrieved
    """
    if obj.id is None:
        try:
            obj.id = get_last_inserted_id(db, table_name)
            _logger.info(f"Retrieved ID {obj.id} for {table_name} after flush")
        except Exception as e:
            _logger.error(f"Failed to retrieve ID for {table_name}: {e}")
            raise RuntimeError(f"Failed to retrieve generated ID for {table_name}: {str(e)}")