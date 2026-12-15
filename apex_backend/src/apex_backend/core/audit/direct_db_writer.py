"""Direct Database Writer for Real-Time Logging

This module provides a simplified, direct approach to writing logs to the Oracle database
without the complex connection management of log_to_db.py. It's specifically designed
to work with the api_logger.py integration.
"""

from __future__ import annotations

import os
import json
import logging
from datetime import datetime
from typing import Dict, Optional
import oracledb

# Configure logging
_logger = logging.getLogger("apex.direct_db_writer")

class DirectDBWriter:
    """Direct database writer for real-time logging."""

    def __init__(self):
        self._connection = None
        self._initialized = False

    def initialize(self) -> bool:
        """Initialize database connection."""
        try:
            # Get Oracle credentials from environment
            oracle_host = os.environ.get("ORACLE_HOST", "172.17.180.88")
            oracle_port = os.environ.get("ORACLE_PORT", "1541")
            oracle_service_name = os.environ.get("ORACLE_SERVICE_NAME", "apexdb2")
            oracle_user = os.environ.get("ORACLE_USER", "apexdb1")
            oracle_password = os.environ.get("ORACLE_PASSWORD", "")

            # Initialize oracledb
            oracledb.init_oracle_client()

            # Create connection
            dsn = oracledb.makedsn(oracle_host, oracle_port, service_name=oracle_service_name)
            self._connection = oracledb.connect(
                user=oracle_user,
                password=oracle_password,
                dsn=dsn
            )

            _logger.info("Direct database connection initialized successfully")
            self._initialized = True
            return True

        except Exception as e:
            _logger.error(f"Failed to initialize direct database connection: {e}")
            self._initialized = False
            return False

    def insert_log_entry(self, user_id: str, feature: str, timestamp: datetime) -> bool:
        """
        Insert a single log entry into Mail_Apex table.

        Args:
            user_id: User identifier
            feature: Feature name
            timestamp: Timestamp of the log entry

        Returns:
            True if insertion successful, False otherwise
        """
        if not self._initialized:
            if not self.initialize():
                return False

        try:
            # Ensure user_id is string for VARCHAR2 column
            user_id_str = str(user_id)
            feature_str = str(feature)

            # Create cursor and execute insert
            with self._connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO Mail_Apex (user_id, feature_name, timestamp, created_at)
                    VALUES (:1, :2, :3, :4)
                """, (user_id_str, feature_str, timestamp, datetime.utcnow()))

            # Commit transaction
            self._connection.commit()

            _logger.debug(f"Inserted log: user_id={user_id_str}, feature={feature_str}")
            return True

        except Exception as e:
            _logger.error(f"Failed to insert log entry: {e}")
            try:
                self._connection.rollback()
            except:
                pass
            return False

    def close(self):
        """Close database connection."""
        if self._connection:
            try:
                self._connection.close()
                _logger.info("Database connection closed")
            except Exception as e:
                _logger.error(f"Error closing database connection: {e}")
            finally:
                self._connection = None
                self._initialized = False

# Global instance
_db_writer = DirectDBWriter()

def get_db_writer() -> DirectDBWriter:
    """Get the global database writer instance."""
    return _db_writer

def initialize_db_writer() -> bool:
    """Initialize the database writer."""
    return _db_writer.initialize()

def insert_log_to_db(user_id: str, feature: str, timestamp: datetime) -> bool:
    """
    Insert a log entry directly to the database.

    Args:
        user_id: User identifier
        feature: Feature name
        timestamp: Timestamp of the log entry

    Returns:
        True if insertion successful, False otherwise
    """
    return _db_writer.insert_log_entry(user_id, feature, timestamp)

# Auto-initialize on import
try:
    initialize_db_writer()
except Exception as e:
    _logger.error(f"Failed to auto-initialize database writer: {e}")