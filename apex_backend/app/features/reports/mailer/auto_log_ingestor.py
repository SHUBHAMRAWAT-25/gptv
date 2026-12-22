"""Automatic Log Ingestor Service

This service automatically ingests logs into the Oracle database in real-time
when users query features. It integrates directly with the logging system
to ensure logs are written to both the log file AND the database simultaneously.

Features:
- Automatic database ingestion on feature queries
- No manual processing required
- Direct database connection (no file reading)
- Graceful error handling
- Real-time processing
"""

from __future__ import annotations

import os
import json
import logging
import threading
import time
from datetime import datetime
from typing import Dict, Any, Optional

import oracledb

# Configure logging
_logger = logging.getLogger("apex.auto_log_ingestor")

class AutoLogIngestor:
    """Automatic log ingestor service."""

    def __init__(self):
        self._connection = None
        self._initialized = False
        self._lock = threading.Lock()
        self._running = False
        self._monitor_thread = None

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

            _logger.info("✅ AutoLogIngestor: Database connection established")
            self._initialized = True
            return True

        except Exception as e:
            _logger.error(f"❌ AutoLogIngestor: Failed to initialize database connection: {e}")
            self._initialized = False
            return False

    def ingest_log(self, user_id: str, feature: str, timestamp: datetime) -> bool:
        """
        Ingest a single log entry into the database.

        Args:
            user_id: User identifier
            feature: Feature name
            timestamp: Timestamp of the log entry

        Returns:
            True if ingestion successful, False otherwise
        """
        if not self._initialized:
            if not self.initialize():
                return False

        try:
            with self._lock:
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

                _logger.debug(f"📝 AutoLogIngestor: Inserted log - user: {user_id_str}, feature: {feature_str}")
                return True

        except Exception as e:
            _logger.error(f"❌ AutoLogIngestor: Failed to insert log: {e}")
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
                _logger.info("🔌 AutoLogIngestor: Database connection closed")
            except Exception as e:
                _logger.error(f"❌ AutoLogIngestor: Error closing connection: {e}")
            finally:
                self._connection = None
                self._initialized = False

# Global instance
_auto_ingestor = AutoLogIngestor()

def get_auto_ingestor() -> AutoLogIngestor:
    """Get the global auto ingestor instance."""
    return _auto_ingestor

def initialize_auto_ingestor() -> bool:
    """Initialize the auto ingestor."""
    return _auto_ingestor.initialize()

def ingest_log_to_db(user_id: str, feature: str, timestamp: datetime) -> bool:
    """
    Ingest a log entry to the database automatically.

    Args:
        user_id: User identifier
        feature: Feature name
        timestamp: Timestamp of the log entry

    Returns:
        True if ingestion successful, False otherwise
    """
    return _auto_ingestor.ingest_log(user_id, feature, timestamp)

# Auto-initialize on import
try:
    initialize_auto_ingestor()
    _logger.info("🚀 AutoLogIngestor: Service initialized and ready")
except Exception as e:
    _logger.error(f"❌ AutoLogIngestor: Failed to auto-initialize: {e}")