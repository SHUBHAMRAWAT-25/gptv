"""Oracle Database Data Access Layer for episodic memory.

Handles persistent storage of conversation turns and embeddings
in the EM_MESSAGE_EMBEDDINGS table.
"""
import os

import asyncio
import hashlib
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Dict, List, Optional
from uuid import uuid4


import oracledb
from app.features.memory.stores.dal_turns import TurnRowsMixin
from app.features.memory.stores.dal_persona import PersonaRowsMixin
from app.features.memory.stores.dal_user_summary import UserSummaryRowsMixin
from app.features.memory.stores.dal_conversation_summary import ConversationSummaryRowsMixin
from app.features.memory.stores.dal_common import (  # noqa: F401  (re-exported; were defined here)
    _FACT_KEY_CLEAN,
    _init_oracledb_thick_mode,
    _persona_facts_from_summary_row,
    MemoryEntry,
    OracleDALError,
    _read_db_text,
    _read_summary_json,
)

logger = logging.getLogger(__name__)


class OracleDAL(
    TurnRowsMixin,
    PersonaRowsMixin,
    UserSummaryRowsMixin,
    ConversationSummaryRowsMixin,
):
    """Data Access Layer for Oracle episodic memory storage.

    Manages the EM_MESSAGE_EMBEDDINGS table for persistent
    conversation storage with content hashing for deduplication.
    """

    TABLE_NAME = "EM_MESSAGE_EMBEDDINGS"
    PERSONA_TABLE = "EM_USER_PERSONA"
    PERSONA_FACTS_TABLE = "EM_PERSONA_FACTS"
    CONVERSATION_STATE_TABLE = "EM_CONVERSATION_STATE"
    SUMMARY_TABLE = "EM_USER_SUMMARY"
    EPISODIC_SUMMARIES_TABLE = "EM_EPISODIC_SUMMARIES"

    # Standardized categories for persona facts
    STANDARDIZED_CATEGORIES = {
        "personal_details",
        "projects",
        "tech_stack",
        "interests",
        "preferences",
        "expertise_areas",
        "work_style",
        "work_contacts",
        "other",
    }

    # Preferred precise keys (extraction should use these; we also accept free-form)
    PREFERRED_FACT_KEYS = {
        "full_name",
        "preferred_name",
        "name",
        "role",
        "title",
        "department",
        "team",
        "company",
        "location",
        "email",
        "phone",
        "manager_name",
        "manager_role",
        "manager_email",
        "skip_manager_name",
        "hr_contact",
        "work_style",
    }
    def __init__(
        self,
        dsn: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        pool_size: int = 5,
        min_connections: int = 1,
        max_connections: int = 10,
    ) -> None:
        """Initialize Oracle DAL.
        
        Args:
            dsn: Oracle connection string (DSN or full connection)
            user: Oracle username
            password: Oracle password
            pool_size: Connection pool size
            min_connections: Minimum pool connections
            max_connections: Maximum pool connections
        """
        self.dsn = (
            dsn
            or os.environ.get("ORACLE_DSN")
            or os.environ.get("DATABASE_URL")
        )
        self.user = user or os.environ.get("ORACLE_USER")
        self.password = password or os.environ.get("ORACLE_PASSWORD")

        def _int_env(key: str, default: int) -> int:
            raw = os.environ.get(key)
            if raw is None or str(raw).strip() == "":
                return default
            return int(raw)

        self.pool_size = _int_env("ORACLE_POOL_SIZE", int(pool_size))
        self.min_connections = _int_env(
            "ORACLE_MIN_CONNECTIONS", int(min_connections)
        )
        self.max_connections = _int_env(
            "ORACLE_MAX_CONNECTIONS", int(max_connections)
        )
        
        # Connection pool
        self._pool: Optional[oracledb.Pool] = None
        self._connected: bool = False

    def _local_sqlite(self):
        """SQLite episodic store when Oracle is off and EPISODIC_LOCAL_SQLITE=1."""
        if self._connected:
            return None
        try:
            from app.features.memory.stores.local_sqlite_store import (
                get_local_episodic_store,
            )

            return get_local_episodic_store()
        except Exception:
            return None
    
    async def start(self) -> None:
        """Initialize the connection pool."""
        if not self.dsn or not self.user or not self.password:
            logger.info(
                "Oracle credentials not configured. "
                "Memory persistence will be unavailable."
            )
            local = self._local_sqlite()
            if local is not None:
                logger.info(
                    "[EPISODIC_LOCAL] SQLite episodic store active at %s",
                    local.db_path,
                )
            return
        
        # Initialize oracledb in thick mode to support national character sets
        # Only attempt thick mode when Oracle is actually configured
        _init_oracledb_thick_mode()
        
        try:
            self._pool = oracledb.create_pool(
                user=self.user,
                password=self.password,
                dsn=self.dsn,
                min=self.min_connections,
                max=self.pool_size,
                increment=1,
            )
            self._connected = True
            logger.info(
                "OracleDAL connected: dsn=%s pool_size=%s",
                self.dsn[:30] + "..." if len(self.dsn) > 30 else self.dsn,
                self.pool_size,
            )
        except Exception as exc:
            logger.warning(
                "OracleDAL connection failed: %s. "
                "Memory persistence will degrade gracefully.",
                exc,
            )
            self._connected = False
    
    @property
    def configured(self) -> bool:
        """Oracle credentials are set (a pool can be created, now or later)."""
        return bool(self.dsn and self.user and self.password)

    async def reconnect(self) -> bool:
        """Create the pool if start() could not (Oracle was down at startup).

        Called periodically by MemoryManager. Runs in a worker thread: pool
        creation waits for the network and must not block the event loop.
        Returns whether Oracle is connected now.
        """
        if self._connected or not self.configured:
            return self._connected
        try:
            pool = await asyncio.to_thread(
                oracledb.create_pool,
                user=self.user,
                password=self.password,
                dsn=self.dsn,
                min=self.min_connections,
                max=self.pool_size,
                increment=1,
            )
        except Exception as exc:
            logger.warning("OracleDAL reconnect failed: %s", exc)
            return False
        self._pool = pool
        self._connected = True
        logger.info("OracleDAL reconnected: pool_size=%s", self.pool_size)
        return True

    async def stop(self) -> None:
        """Close the connection pool."""
        if self._pool:
            try:
                self._pool.close()
            except Exception as exc:
                logger.warning("Error closing Oracle pool: %s", exc)
            finally:
                self._pool = None
                self._connected = False
                logger.info("OracleDAL disconnected")
    
    @asynccontextmanager
    async def _get_connection(self) -> AsyncIterator[oracledb.Connection]:
        """Get a connection from the pool."""
        if not self._pool or not self._connected:
            raise OracleDALError("Oracle connection not available")
        
        conn = self._pool.acquire()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self._pool.release(conn)
    
    def _compute_content_hash(self, content: str) -> str:
        """Compute SHA256 hash for content deduplication."""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    async def health_check(self) -> Dict[str, Any]:
        """Get detailed health status."""
        local = self._local_sqlite()
        if local is not None:
            return local.health()

        status = {
            "service": "oracle",
            "connected": self._connected,
            "pool_size": self.pool_size,
            "min_connections": self.min_connections,
            "max_connections": self.max_connections,
        }
        
        if self._connected and self._pool:
            try:
                async with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT 1 FROM DUAL")
                    cursor.fetchone()
                    status["healthy"] = True
            except Exception as exc:
                status["healthy"] = False
                status["error"] = str(exc)
        else:
            status["healthy"] = False
        
        return status
