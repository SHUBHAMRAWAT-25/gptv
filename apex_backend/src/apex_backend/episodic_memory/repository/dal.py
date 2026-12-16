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

_FACT_KEY_CLEAN = re.compile(r"[^a-z0-9_]+")

import oracledb

logger = logging.getLogger(__name__)


def _init_oracledb_thick_mode() -> None:
    """Initialize oracledb in thick mode to support national character sets.
    
    This is required when the Oracle database uses national character sets
    (like AL16UTF16) that are not supported in thin mode.
    
    Note: If Oracle Instant Client is not installed, this will fail gracefully
    and the application will continue to run in thin mode (which is the default
    mode for oracledb and supports most use cases).
    """
    import io
    import contextlib
    
    try:
        # Check if already initialized (thick mode can only be initialized once)
        if hasattr(oracledb, 'thick_mode_initialized'):
            return
        
        # Suppress stderr during initialization to prevent Oracle client error
        # messages from triggering UnicodeDecodeError in the redirector
        stderr_capture = io.StringIO()
        with contextlib.redirect_stderr(stderr_capture):
            # Initialize in thick mode with default Oracle Instant Client location
            # The library will look for instantclient in standard locations
            oracledb.init_oracle_client()
        
        oracledb.thick_mode_initialized = True
        logger.info("oracledb initialized in thick mode for national character set support")
    except Exception as e:
        # If initialization fails, log at INFO level (not WARNING) because
        # thin mode is the expected fallback when Oracle Instant Client is not installed.
        # Only log as WARNING if the user explicitly configured Oracle but the client
        # library is missing - this is a configuration issue, not an error.
        logger.info(f"oracledb thick mode not available (Oracle Instant Client not installed), continuing in thin mode: {e}")
        oracledb.thick_mode_initialized = False


def _persona_facts_from_summary_row(
    summary_data: Dict[str, Any],
) -> List[Dict[str, str]]:
    """Turn one EM_USER_SUMMARY JSON object into chat persona facts.

    Preserve summary fields as written instead of inferring identities or roles.
    """
    def category_for(path: str) -> str:
        root = path.split(".", 1)[0]
        if root == "profile" or root.startswith("profile_"):
            return "personal_details"
        if root == "technical_skills" or root.startswith("technical_skills_"):
            return "tech_stack"
        if root in {"technical_preferences", "response_preferences"} or root.startswith(
            ("technical_preferences_", "response_preferences_")
        ):
            return "preferences"
        if root in {"current_projects", "previous_projects"} or root.startswith(
            ("current_projects_", "previous_projects_")
        ):
            return "projects"
        if root == "professional_experience" or root.startswith("professional_experience_"):
            return "expertise_areas"
        if root == "team_structure" or root.startswith("team_structure_"):
            return "work_contacts"
        return "other"

    def flatten(value: Any, path: str) -> List[Dict[str, str]]:
        if value is None or value == "":
            return []
        if isinstance(value, dict):
            facts: List[Dict[str, str]] = []
            for key, nested in value.items():
                nested_path = f"{path}.{key}" if path else str(key)
                facts.extend(flatten(nested, nested_path))
            return facts
        if isinstance(value, list):
            if not value:
                return []
            if all(not isinstance(item, (dict, list)) for item in value):
                text = ", ".join(str(item) for item in value if item not in (None, ""))
                return ([{
                    "key": path.replace(".", "_"),
                    "value": text,
                    "category": category_for(path),
                }] if text else [])
            facts = []
            for index, item in enumerate(value):
                facts.extend(flatten(item, f"{path}_{index}"))
            return facts
        text = str(value).strip()
        if not text:
            return []
        return [{
            "key": _FACT_KEY_CLEAN.sub("_", path.lower()).strip("_"),
            "value": text,
            "category": category_for(path),
        }]

    return flatten(summary_data, "")


@dataclass
class MemoryEntry:
    """Represents a single memory entry in the database."""

    message_id: str
    conversation_id: str
    login_id: str
    role: str
    content: str
    embedding_text: Optional[str] = None
    content_hash: Optional[str] = None
    model_name: Optional[str] = None
    embedding_dim: Optional[int] = None
    sequence_no: int = 0
    timestamp_ms: Optional[int] = None
    created_at: Optional[Any] = None
    updated_at: Optional[Any] = None
    memory_type: str = "turn"

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "message_id": self.message_id,
            "conversation_id": self.conversation_id,
            "login_id": self.login_id,
            "role": self.role,
            "content": self.content,
            "embedding_text": self.embedding_text,
            "content_hash": self.content_hash,
            "model_name": self.model_name,
            "embedding_dim": self.embedding_dim,
            "sequence_no": self.sequence_no,
            "timestamp_ms": self.timestamp_ms,
            "created_at": str(self.created_at) if self.created_at else None,
            "updated_at": str(self.updated_at) if self.updated_at else None,
            "memory_type": self.memory_type,
        }


class OracleDALError(Exception):
    """Raised when Oracle database operations fail."""

    pass


def _read_db_text(value: Any) -> str:
    """Convert an oracle VARCHAR/CLOB value to text"""
    if value is None:
        return ""

    #Oracle CLOB/LOB
    if hasattr(value, "read"):
        value = value.read()

    if isinstance(value, bytes):
        return value.decode("utf-8", errors= "replace")

    return str(value)


def _read_summary_json(value: Any) -> Optional[Dict[str, Any]]:
    """Decode Oracle native JSON, CLOB or JSON text without hiding read errors.

    Only SQL NULL represents an absent profile. Malformed JSON and valid
    JSON of a different shape must not be used as an empty profile.
    """
    if value is None:
        return None
    if hasattr(value, "read"):
        value = value.read()
    data = value if isinstance(value, dict) else json.loads(value)
    if not isinstance(data, dict):
        raise OracleDALError("SUMMARY_JSON must contain a JSON object")
    return data


class OracleDAL:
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
            from apex_backend.episodic_memory.repository.local_sqlite_store import (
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
    
    async def store_memory(
        self,
        memory: MemoryEntry,
    ) -> bool:
        """Store or update a memory entry.

        Uses content_hash for deduplication. If an entry with the
        same content_hash exists for the same conversation, it will
        be updated rather than duplicated.

        Args:
            memory: Memory entry to store

        Returns:
            True if successful
        """
        if not self._connected:
            logger.warning(
                "=== ORACLE STORE_MEMORY SKIPPED: ORACLE NOT CONNECTED ===",
                extra={
                    "message_id": memory.message_id,
                    "conversation_id": memory.conversation_id,
                    "login_id": memory.login_id
                }
            )
            return False

        logger.info(
            "=== ORACLE STORE_MEMORY STARTED ===",
            extra={
                "message_id": memory.message_id,
                "conversation_id": memory.conversation_id,
                "login_id": memory.login_id,
                "role": memory.role,
                "content_length": len(memory.content) if memory.content else 0,
                "content_hash": memory.content_hash,
                "model_name": memory.model_name,
                "embedding_dim": memory.embedding_dim,
                "sequence_no": memory.sequence_no,
                "timestamp_ms": memory.timestamp_ms,
                "memory_type": memory.memory_type
            }
        )

        if not memory.content_hash:
            memory.content_hash = self._compute_content_hash(
                memory.content
            )
            logger.info(
                "=== ORACLE COMPUTED CONTENT_HASH ===",
                extra={
                    "message_id": memory.message_id,
                    "content_hash": memory.content_hash
                }
            )

        if not memory.timestamp_ms:
            memory.timestamp_ms = int(time.time() * 1000)
            logger.info(
                "=== ORACLE SET TIMESTAMP_MS ===",
                extra={
                    "message_id": memory.message_id,
                    "timestamp_ms": memory.timestamp_ms
                }
            )

        logger.info(
            "=== ORACLE CHECKING FOR EXISTING ENTRY ===",
            extra={
                "message_id": memory.message_id,
                "content_hash": memory.content_hash,
                "conversation_id": memory.conversation_id,
                "login_id": memory.login_id,
                "role": memory.role
            }
        )

        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                # Check if entry exists with same content_hash
                cursor.execute(
                    f"""
                    SELECT ID, SEQUENCE_NO 
                    FROM {self.TABLE_NAME}
                    WHERE CONTENT_HASH = :content_hash
                    AND LOGIN_ID = :login_id
                    AND CONVERSATION_ID = :conversation_id
                    AND ROLE = :role
                    """,
                    {
                        "content_hash": memory.content_hash,
                        "login_id": memory.login_id,
                        "conversation_id": memory.conversation_id,
                        "role": memory.role,
                    },
                )
                existing = cursor.fetchone()

                logger.info(
                    "=== ORACLE SELECT RESULT ===",
                    extra={
                        "message_id": memory.message_id,
                        "existing_entry_found": existing is not None,
                        "existing_id": existing[0] if existing else None,
                        "existing_sequence_no": existing[1] if existing else None
                    }
                )

                if existing:
                    # Update existing entry
                    existing_id, existing_seq = existing
                    logger.info(
                        "=== ORACLE UPDATING EXISTING ENTRY ===",
                        extra={
                            "message_id": memory.message_id,
                            "existing_id": existing_id,
                            "existing_sequence_no": existing_seq
                        }
                    )
                    cursor.execute(
                        f"""
                        UPDATE {self.TABLE_NAME}
                        SET MESSAGE_ID = :message_id,
                            EMBEDDING_TEXT = :embedding_text,
                            CONTENT = :content,
                            MODEL_NAME = :model_name,
                            EMBEDDING_DIM = :embedding_dim,
                            SEQUENCE_NO = :sequence_no,
                            TIMESTAMP_MS = :timestamp_ms,
                            MEMORY_TYPE = :memory_type,
                            UPDATED_AT = SYSTIMESTAMP
                        WHERE ID = :id
                        """,
                        {
                            "message_id": memory.message_id,
                            "embedding_text": memory.embedding_text,
                            "content": memory.content,
                            "model_name": memory.model_name,
                            "embedding_dim": memory.embedding_dim,
                            "sequence_no": memory.sequence_no,
                            "timestamp_ms": memory.timestamp_ms,
                            "memory_type": memory.memory_type,
                            "id": existing_id,
                        },
                    )
                    logger.info(
                        "=== ORACLE UPDATE SUCCESSFUL ===",
                        extra={
                            "message_id": memory.message_id,
                            "existing_id": existing_id
                        }
                    )
                else:
                    # Insert new entry (ID is auto-generated by Oracle identity column)
                    logger.info(
                        "=== ORACLE INSERTING NEW ENTRY ===",
                        extra={
                            "message_id": memory.message_id
                        }
                    )
                    cursor.execute(
                        f"""
                        INSERT INTO {self.TABLE_NAME}
                        (MESSAGE_ID, CONVERSATION_ID, LOGIN_ID,
                         ROLE, EMBEDDING_TEXT, CONTENT, CONTENT_HASH,
                         MODEL_NAME, EMBEDDING_DIM, SEQUENCE_NO,
                         TIMESTAMP_MS, MEMORY_TYPE, CREATED_AT, UPDATED_AT)
                        VALUES
                        (:message_id, :conversation_id, :login_id,
                         :role, :embedding_text, :content, :content_hash,
                         :model_name, :embedding_dim, :sequence_no,
                         :timestamp_ms, :memory_type, SYSTIMESTAMP, SYSTIMESTAMP)
                        """,
                        {
                            "message_id": memory.message_id,
                            "conversation_id": memory.conversation_id,
                            "login_id": memory.login_id,
                            "role": memory.role,
                            "embedding_text": memory.embedding_text,
                            "content": memory.content,
                            "content_hash": memory.content_hash,
                            "model_name": memory.model_name,
                            "embedding_dim": memory.embedding_dim,
                            "sequence_no": memory.sequence_no,
                            "timestamp_ms": memory.timestamp_ms,
                            "memory_type": memory.memory_type,
                        },
                    )
                    logger.info(
                        "=== ORACLE INSERT SUCCESSFUL ===",
                        extra={
                            "message_id": memory.message_id
                        }
                    )

                return True
            except Exception as exc:
                logger.error(
                    "=== ORACLE STORE_MEMORY FAILED ===",
                    extra={
                        "message_id": memory.message_id,
                        "error": str(exc),
                        "exception_type": type(exc).__name__
                    },
                    exc_info=True
                )
                raise OracleDALError(f"Store memory failed: {exc}")
    
    async def list_conversation_summary_candidates(
        self,
        login_id: str,
        exclude_conversation_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Return one user's non-active conversation summaries for backend ranking.
 
        This deliberately does not expose data to the frontend or LLM. Its
        caller must reduce these rows to candidate IDs, obtain consent, and
        then use get_conversation_summaries_by_ids() to load only approved
        summaries into the model context.
        """
        login_id = (login_id or "").strip()
        safe_limit = max(1, min(int(limit or 50), 200))
        if not login_id:
            return []
        local = self._local_sqlite()
        if local is not None:
            return local.list_conversation_summaries(
                login_id,
                exclude_conversation_id=exclude_conversation_id,
                limit=safe_limit,
            )
        if not self._connected:
            return []
 
        params: Dict[str, Any] = {
            "login_id": login_id,
            "limit": safe_limit,
        }
        active_clause = ""
        if exclude_conversation_id:
            active_clause = "AND CONVERSATION_ID != :exclude_conversation_id"
            params["exclude_conversation_id"] = exclude_conversation_id
 
        sql = f"""
            SELECT CONVERSATION_ID, SUMMARY_TEXT, SUMMARY_JSON, UPDATED_AT
            FROM (
                SELECT CONVERSATION_ID, SUMMARY_TEXT, SUMMARY_JSON, UPDATED_AT
                FROM {self.EPISODIC_SUMMARIES_TABLE}
                WHERE LOGIN_ID = :login_id
                  {active_clause}
                  AND SUMMARY_TEXT IS NOT NULL
                ORDER BY UPDATED_AT DESC
            )
            WHERE ROWNUM <= :limit
        """
 
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(sql, params)
 
            candidates: List[Dict[str, Any]] = []
            for row in cursor.fetchall():
                conversation_id = str(row[0] or "").strip()
                summary = _read_db_text(row[1]).strip()
                summary_json = _read_db_text(row[2]).strip()
 
                if not conversation_id or not summary:
                    continue
 
                topic = ""
                if summary_json:
                    try:
                        metadata = json.loads(summary_json)
                        if isinstance(metadata, dict):
                            topic = str(metadata.get("topic") or "").strip()
                    except json.JSONDecodeError:
                        pass
 
                updated_at = row[3]
                timestamp_ms = 0
                if hasattr(updated_at, "timestamp"):
                    try:
                        timestamp_ms = int(updated_at.timestamp() * 1000)
                    except (OverflowError, OSError, TypeError, ValueError):
                        pass
 
                candidates.append(
                    {
                        "conversation_id": conversation_id,
                        "summary": summary,
                        "topic": topic,
                        "timestamp_ms": timestamp_ms,
                    }
                )
 
            return candidates



    async def get_existing_conversation_summary_ids(
        self,
        login_id: str,
        conversation_ids: List[str],
        exclude_conversation_id: Optional[str] = None,
    ) -> set[str]:
        """Return only IDs that have a non-empty durable summary."""
        login_id = (login_id or "").strip()
        ids: List[str] = []
        seen: set[str] = set()
 
        for raw_id in conversation_ids or []:
            conversation_id = str(raw_id or "").strip()
            if (
                not conversation_id
                or conversation_id == exclude_conversation_id
                or conversation_id in seen
            ):
                continue
            seen.add(conversation_id)
            ids.append(conversation_id)
 
        if not login_id or not ids or not self._connected:
            return set()
 
        binds = ", ".join(f":cid_{index}" for index in range(len(ids)))
        params: Dict[str, Any] = {"login_id": login_id}
        for index, conversation_id in enumerate(ids):
            params[f"cid_{index}"] = conversation_id
 
        sql = f"""
            SELECT CONVERSATION_ID
            FROM {self.EPISODIC_SUMMARIES_TABLE}
            WHERE LOGIN_ID = :login_id
              AND CONVERSATION_ID IN ({binds})
              AND SUMMARY_TEXT IS NOT NULL
        """
 
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(sql, params)
            return {
                str(row[0] or "").strip()
                for row in cursor.fetchall()
                if str(row[0] or "").strip()
            }






    async def upsert_conversation_summary(
        self,
        login_id: str,
        conversation_id: str,
        summary_content: str,
        topic: Optional[str],
        source_turn_count: int,
        consolidated_through_ts_ms: int,
        summary_timestamp_ms: int,
        model_name: Optional[str] = None,
    ) -> bool:
        """Insert or update one durable conversation summary."""
        summary_content = (summary_content or "").strip()
        if not summary_content:
            raise OracleDALError("Conversation summary content is empty")

        local = self._local_sqlite()
        if local is not None:
            meta = {
                "topic": (topic or "").strip() or None,
                "source_turn_count": int(source_turn_count),
                "consolidated_through_ts_ms": int(consolidated_through_ts_ms),
                "summary_timestamp_ms": int(summary_timestamp_ms),
                "model_name": model_name,
            }
            return local.upsert_episodic_summary(
                login_id=login_id,
                conversation_id=conversation_id,
                summary_text=summary_content,
                summary_json=meta,
            )

        if not self._connected:
            logger.warning(
                "Skipped EM_EPISODIC_SUMMARIES upsert; Oracle is not connected. "
                "conversation=%s login=%s",
                conversation_id,
                login_id,
            )
            return False
 
        summary_json = json.dumps(
            {
                "topic": (topic or "").strip() or None,
                "source_turn_count": int(source_turn_count),
                "consolidated_through_ts_ms": int(consolidated_through_ts_ms),
                "summary_timestamp_ms": int(summary_timestamp_ms),
                "model_name": model_name,
            },
            ensure_ascii=False,
        )
 
        params = {
            "login_id": login_id,
            "conversation_id": conversation_id,
            "summary_text": summary_content,
            "summary_json": summary_json,
            "last_processed_seq": int(source_turn_count),
        }
 
        update_sql = """
            UPDATE EM_EPISODIC_SUMMARIES
            SET SUMMARY_TEXT = :summary_text,
                SUMMARY_JSON = :summary_json,
                LAST_PROCESSED_SEQ = :last_processed_seq,
                VERSION_NUMBER = NVL(VERSION_NUMBER, 0) + 1,
                UPDATED_AT = SYSTIMESTAMP
            WHERE LOGIN_ID = :login_id
              AND CONVERSATION_ID = :conversation_id"""
 
        insert_sql = """
            INSERT INTO EM_EPISODIC_SUMMARIES
                (LOGIN_ID, CONVERSATION_ID, SUMMARY_TEXT,
                 SUMMARY_JSON, VERSION_NUMBER, LAST_PROCESSED_SEQ,
                 CREATED_AT, UPDATED_AT)
            VALUES
                (:login_id, :conversation_id, :summary_text,
                 :summary_json, 1, :last_processed_seq,
                 SYSTIMESTAMP, SYSTIMESTAMP)"""
 
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.setinputsizes(
                    summary_text=oracledb.DB_TYPE_CLOB,
                    summary_json=oracledb.DB_TYPE_CLOB,
                )
                cursor.execute(update_sql, params)
 
                if cursor.rowcount == 0:
                    try:
                        cursor.execute(insert_sql, params)
                    except oracledb.IntegrityError:
                        cursor.execute(update_sql, params)
 
                logger.info(
                    "Upserted episodic summary conversation=%s login=%s turns=%d",
                    conversation_id,
                    login_id,
                    source_turn_count,
                )
                return True
            except Exception as exc:
                logger.error(
                    "Failed to upsert episodic summary conversation=%s login=%s: %s",
                    conversation_id,
                    login_id,
                    exc,
                    exc_info=True,
                )
                raise OracleDALError(
                    f"Conversation summary upsert failed: {exc}"
                )

    
    async def store_batch_memories(
        self, memories: List[MemoryEntry]
    ) -> int:
        """Store multiple memory entries in a single transaction.

        Args:
            memories: List of memory entries to store

        Returns:
            Number of memories successfully stored
        """
        if not self._connected:
            logger.warning(
                "=== ORACLE STORE_BATCH_MEMORIES SKIPPED: ORACLE NOT CONNECTED ===",
                extra={
                    "batch_size": len(memories)
                }
            )
            return 0

        logger.info(
            "=== ORACLE STORE_BATCH_MEMORIES STARTED ===",
            extra={
                "batch_size": len(memories),
                "memory_types": [m.memory_type for m in memories],
                "conversation_ids": [m.conversation_id for m in memories]
            }
        )

        for i, memory in enumerate(memories):
            logger.info(
                "=== ORACLE PROCESSING BATCH MEMORY %d/%d ===",
                extra={
                    "index": i + 1,
                    "total": len(memories),
                    "message_id": memory.message_id,
                    "conversation_id": memory.conversation_id,
                    "login_id": memory.login_id,
                    "role": memory.role,
                    "content_length": len(memory.content) if memory.content else 0,
                    "content_hash": memory.content_hash,
                    "model_name": memory.model_name,
                    "embedding_dim": memory.embedding_dim,
                    "sequence_no": memory.sequence_no,
                    "timestamp_ms": memory.timestamp_ms,
                    "memory_type": memory.memory_type
                }
            )

        stored = 0
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                for memory in memories:
                    if not memory.content_hash:
                        memory.content_hash = self._compute_content_hash(
                            memory.content
                        )
                        logger.info(
                            "=== ORACLE COMPUTED CONTENT_HASH FOR BATCH ===",
                            extra={
                                "message_id": memory.message_id,
                                "content_hash": memory.content_hash
                            }
                        )

                    if not memory.timestamp_ms:
                        memory.timestamp_ms = int(time.time() * 1000)
                        logger.info(
                            "=== ORACLE SET TIMESTAMP_MS FOR BATCH ===",
                            extra={
                                "message_id": memory.message_id,
                                "timestamp_ms": memory.timestamp_ms
                            }
                        )

                    # Simple INSERT with unique key on MESSAGE_ID (primary key)
                    logger.info(
                        "=== ORACLE INSERTING BATCH MEMORY ===",
                        extra={
                            "message_id": memory.message_id,
                            "conversation_id": memory.conversation_id
                        }
                    )

                    cursor.execute(
                        f"""
                        INSERT INTO {self.TABLE_NAME}
                            (MESSAGE_ID, CONVERSATION_ID, LOGIN_ID,
                             ROLE, EMBEDDING_TEXT, CONTENT, CONTENT_HASH,
                             MODEL_NAME, EMBEDDING_DIM, SEQUENCE_NO,
                             TIMESTAMP_MS, MEMORY_TYPE, CREATED_AT)
                        VALUES
                            (:message_id, :conversation_id, :login_id,
                             :role, :embedding_text, :content, :content_hash,
                             :model_name, :embedding_dim, :sequence_no,
                             :timestamp_ms, :memory_type, SYSTIMESTAMP)
                        """,
                        {
                            "message_id": memory.message_id,
                            "login_id": memory.login_id,
                            "conversation_id": memory.conversation_id,
                            "role": memory.role,
                            "embedding_text": memory.embedding_text,
                            "content": memory.content,
                            "content_hash": memory.content_hash,
                            "model_name": memory.model_name,
                            # Stored so per-turn summaries are not read back
                            # as conversation turns (MEMORY_TYPE was NULL).
                            "embedding_dim": memory.embedding_dim,
                            "sequence_no": memory.sequence_no,
                            "timestamp_ms": memory.timestamp_ms,
                            "memory_type": memory.memory_type or "turn",
                        },
                    )
                    stored += 1
                    logger.info(
                        "=== ORACLE MERGE SUCCESSFUL FOR BATCH MEMORY ===",
                        extra={
                            "message_id": memory.message_id,
                            "stored_count": stored
                        }
                    )

                conn.commit()
                logger.info(
                    "=== ORACLE STORE_BATCH_MEMORIES SUCCESSFUL ===",
                    extra={
                        "stored_count": stored,
                        "batch_size": len(memories)
                    }
                )
                return stored
            except Exception as exc:
                conn.rollback()
                logger.error(
                    "=== ORACLE STORE_BATCH_MEMORIES FAILED ===",
                    extra={
                        "error": str(exc),
                        "exception_type": type(exc).__name__,
                        "batch_size": len(memories)
                    },
                    exc_info=True
                )
                raise OracleDALError(f"Batch store failed: {exc}")
    async def upsert_persona_facts(
        self, login_id: str, facts: List[Dict[str, str]]
    ) -> int:
        """Upsert durable persona facts for a user (auto-provisions the persona).

        Exactly one persona per login_id (enforced by UQ_EM_USER_PERSONA_LOGIN).
        Facts are upserted by (persona_id, fact_key) via MERGE, so restating the
        same key (e.g. a changed preference) updates the existing row instead of
        growing the table unbounded.

        Args:
            login_id: User login identifier
            facts: List of {"key": str, "value": str, "category": Optional[str]}

        Returns:
            Number of facts upserted
        """
        if not self._connected or not facts:
            logger.info(
                "=== ORACLE UPSERT_PERSONA_FACTS SKIPPED ===",
                extra={
                    "login_id": login_id,
                    "facts_count": len(facts),
                    "reason": "not_connected_or_no_facts"
                }
            )
            return 0

        # Consolidate facts by category
        consolidated_facts = self._consolidate_persona_facts(facts)

        logger.info(
            "=== ORACLE UPSERT_PERSONA_FACTS STARTED ===",
            extra={
                "login_id": login_id,
                "raw_facts_count": len(facts),
                "consolidated_facts_count": len(consolidated_facts)
            }
        )

        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                stored = 0
                for fact in consolidated_facts:
                    key = (fact.get("key") or "").strip()[:128]
                    value = (fact.get("value") or "").strip()[:1024]
                    category = (fact.get("category") or "other").strip().lower()

                    # Normalize category: handle hyphens, spaces, extra underscores
                    category = category.replace("-", "_").replace(" ", "_")
                    category = "_".join(c for c in category.split("_") if c)  # remove empty parts

                    if category not in self.STANDARDIZED_CATEGORIES:
                        logger.debug(
                            "=== ORACLE CATEGORY NORMALIZATION ===",
                            extra={
                                "original_category": fact.get("category"),
                                "normalized_category": category,
                                "will_use": "other" if category not in self.STANDARDIZED_CATEGORIES else category,
                                "valid_categories": sorted(self.STANDARDIZED_CATEGORIES)
                            }
                        )
                        category = "other"
                    if not key or not value:
                        continue

                    logger.info(
                        "=== ORACLE UPSERTING PERSONA FACT ===",
                        extra={
                            "login_id": login_id,
                            "fact_key": key,
                            "fact_value_preview": value[:100],
                            "category": category,
                            "standardized_categories": sorted(self.STANDARDIZED_CATEGORIES)
                        }
                    )

                    # Ensure category is always in the standardized set
                    if category not in self.STANDARDIZED_CATEGORIES:
                        logger.warning(
                            "=== ORACLE CATEGORY NOT STANDARDIZED - USING 'other' ===",
                            extra={
                                "login_id": login_id,
                                "original_category": category,
                                "fact_key": key,
                                "fact_value_preview": value[:100]
                            }
                        )
                        category = "other"

                    try:
                        if self._upsert_single_persona_fact(
                            cursor, login_id, key, value, category
                        ):
                            stored += 1
                    except oracledb.IntegrityError as exc:
                        # Category check constraint: retry once under "other"
                        err = str(exc)
                        category_violation = (
                            "CK_EM_PERSONA_FACTS_CATEGORY" in err
                            or "EM_FACTS_CATEGORY_CHK" in err
                            or "ORA-02290" in err
                        )
                        if category_violation and category != "other":
                            logger.warning(
                                "Category constraint hit for key=%s category=%s; "
                                "retrying as 'other'",
                                key,
                                category,
                            )
                            try:
                                if self._upsert_single_persona_fact(
                                    cursor, login_id, key, value, "other"
                                ):
                                    stored += 1
                            except Exception as fallback_exc:
                                logger.error(
                                    "Persona fact storage failed even with "
                                    "category fallback: login=%s key=%s err=%s",
                                    login_id,
                                    key,
                                    fallback_exc,
                                    exc_info=True,
                                )
                        else:
                            logger.error(
                                "Persona fact integrity error: login=%s key=%s err=%s",
                                login_id,
                                key,
                                exc,
                                exc_info=True,
                            )
                    except oracledb.DatabaseError as exc:
                        err = str(exc)
                        if ("ORA-02290" in err or "CATEGORY" in err.upper()) and category != "other":
                            try:
                                if self._upsert_single_persona_fact(
                                    cursor, login_id, key, value, "other"
                                ):
                                    stored += 1
                                    continue
                            except Exception:
                                pass
                        logger.error(
                            "Persona fact storage failed: login=%s key=%s err=%s",
                            login_id,
                            key,
                            exc,
                            exc_info=True,
                        )
                    except Exception as exc:
                        logger.error(
                            "Persona fact storage failed: login=%s key=%s err=%s",
                            login_id,
                            key,
                            exc,
                            exc_info=True,
                        )

                conn.commit()
                logger.info(
                    "=== ORACLE UPSERT_PERSONA_FACTS SUCCESSFUL ===",
                    extra={
                        "login_id": login_id,
                        "stored_count": stored
                    }
                )
                return stored
            except Exception as exc:
                conn.rollback()
                logger.error(
                    "=== ORACLE UPSERT_PERSONA_FACTS FAILED ===",
                    extra={
                        "login_id": login_id,
                        "error": str(exc),
                        "exception_type": type(exc).__name__
                    },
                    exc_info=True
                )
                return 0

    def _normalize_fact_key(self, key: str) -> str:
        """Normalize a fact key to lowercase snake_case for stable upserts."""
        normalized = (key or "").strip().lower().replace("-", "_").replace(" ", "_")
        normalized = _FACT_KEY_CLEAN.sub("_", normalized)
        normalized = "_".join(part for part in normalized.split("_") if part)
        # Map common aliases to canonical precise keys
        aliases = {
            "manager": "manager_name",
            "my_manager": "manager_name",
            "boss": "manager_name",
            "reporting_manager": "manager_name",
            "mgr": "manager_name",
            "full_name": "full_name",
            "my_name": "full_name",
            "username": "preferred_name",
            "job_title": "title",
            "designation": "title",
            "job_role": "role",
        }
        return aliases.get(normalized, normalized)[:128]

    def _normalize_fact_value(self, value: Any) -> str:
        """Coerce fact values to a clean single string (no list blobs)."""
        if value is None:
            return ""
        if isinstance(value, list):
            parts = [str(v).strip() for v in value if v is not None and str(v).strip()]
            return ", ".join(parts)[:1024]
        return str(value).strip()[:1024]

    def _upsert_single_persona_fact(
        self,
        cursor: Any,
        login_id: str,
        key: str,
        value: str,
        category: str,
    ) -> bool:
        """Update existing (login_id, fact_key) or insert a new precise fact row.

        Matches EM_PERSONA_FACTS schema:
          ID (identity), PERSONA_ID, LOGIN_ID, FACT_KEY, FACT_VALUE, CATEGORY, ...
        """
        cursor.execute(
            f"""
            UPDATE {self.PERSONA_FACTS_TABLE}
               SET FACT_VALUE = :fact_value,
                   CATEGORY = :category,
                   UPDATED_AT = SYSTIMESTAMP
             WHERE LOGIN_ID = :login_id
               AND FACT_KEY = :fact_key
            """,
            {
                "fact_value": value,
                "category": category,
                "login_id": login_id,
                "fact_key": key,
            },
        )
        if cursor.rowcount and cursor.rowcount > 0:
            return True

        persona_id = self._ensure_persona_sync(cursor, login_id)

        insert_sql_variants = [
            # Canonical schema (oracle-init / EPISODIC_MEMORY_ORACLE_SCHEMA)
            (
                f"""
                INSERT INTO {self.PERSONA_FACTS_TABLE}
                    (PERSONA_ID, LOGIN_ID, FACT_KEY, FACT_VALUE, CATEGORY,
                     CREATED_AT, UPDATED_AT)
                VALUES
                    (:persona_id, :login_id, :fact_key, :fact_value, :category,
                     SYSTIMESTAMP, SYSTIMESTAMP)
                """,
                {
                    "persona_id": persona_id,
                    "login_id": login_id,
                    "fact_key": key,
                    "fact_value": value,
                    "category": category,
                },
            ),
            # Minimal columns if UPDATED_AT missing
            (
                f"""
                INSERT INTO {self.PERSONA_FACTS_TABLE}
                    (PERSONA_ID, LOGIN_ID, FACT_KEY, FACT_VALUE, CATEGORY, CREATED_AT)
                VALUES
                    (:persona_id, :login_id, :fact_key, :fact_value, :category, SYSTIMESTAMP)
                """,
                {
                    "persona_id": persona_id,
                    "login_id": login_id,
                    "fact_key": key,
                    "fact_value": value,
                    "category": category,
                },
            ),
        ]

        last_exc: Optional[Exception] = None
        for sql, params in insert_sql_variants:
            try:
                cursor.execute(sql, params)
                return True
            except oracledb.IntegrityError as exc:
                # Unique race or category check — try update / category fallback outside
                last_exc = exc
                cursor.execute(
                    f"""
                    UPDATE {self.PERSONA_FACTS_TABLE}
                       SET FACT_VALUE = :fact_value,
                           CATEGORY = :category,
                           UPDATED_AT = SYSTIMESTAMP
                     WHERE LOGIN_ID = :login_id
                       AND FACT_KEY = :fact_key
                    """,
                    {
                        "fact_value": value,
                        "category": category,
                        "login_id": login_id,
                        "fact_key": key,
                    },
                )
                if cursor.rowcount and cursor.rowcount > 0:
                    return True
                raise
            except oracledb.DatabaseError as exc:
                # Wrong column set — try next variant
                err = str(exc)
                if "ORA-00904" in err:
                    last_exc = exc
                    continue
                raise

        if last_exc:
            raise last_exc
        return False

    def _ensure_persona_sync(self, cursor: Any, login_id: str) -> Any:
        """Get or create EM_USER_PERSONA row; return its numeric ID / PERSONA_ID."""
        # Production schema uses ID as PK; some older drafts used PERSONA_ID.
        for id_col in ("ID", "PERSONA_ID"):
            try:
                cursor.execute(
                    f"SELECT {id_col} FROM {self.PERSONA_TABLE} WHERE LOGIN_ID = :login_id",
                    {"login_id": login_id},
                )
                row = cursor.fetchone()
                if row:
                    return row[0]
                break
            except oracledb.DatabaseError as exc:
                if "ORA-00904" in str(exc):
                    continue
                raise

        # Insert new persona (identity column generates ID)
        try:
            cursor.execute(
                f"""
                INSERT INTO {self.PERSONA_TABLE} (LOGIN_ID, CREATED_AT, UPDATED_AT)
                VALUES (:login_id, SYSTIMESTAMP, SYSTIMESTAMP)
                """,
                {"login_id": login_id},
            )
        except oracledb.DatabaseError:
            # Fallback: explicit PERSONA_ID column schemas
            try:
                persona_id = str(uuid4())
                cursor.execute(
                    f"""
                    INSERT INTO {self.PERSONA_TABLE}
                        (PERSONA_ID, LOGIN_ID, CREATED_AT, UPDATED_AT)
                    VALUES (:persona_id, :login_id, SYSTIMESTAMP, SYSTIMESTAMP)
                    """,
                    {"persona_id": persona_id, "login_id": login_id},
                )
            except oracledb.IntegrityError:
                pass  # concurrent insert — re-select below

        for id_col in ("ID", "PERSONA_ID"):
            try:
                cursor.execute(
                    f"SELECT {id_col} FROM {self.PERSONA_TABLE} WHERE LOGIN_ID = :login_id",
                    {"login_id": login_id},
                )
                row = cursor.fetchone()
                if row:
                    return row[0]
            except oracledb.DatabaseError as exc:
                if "ORA-00904" in str(exc):
                    continue
                raise

        raise OracleDALError(f"Failed to provision persona for login_id={login_id}")

    def _consolidate_persona_facts(
        self, facts: List[Dict[str, str]]
    ) -> List[Dict[str, str]]:
        """Keep precise per-key facts (do NOT collapse a category into one blob).

        Later facts with the same normalized key win within the batch so a
        corrected value (e.g. updated manager name) replaces the older one.
        """
        by_key: Dict[str, Dict[str, str]] = {}
        for fact in facts or []:
            raw_key = fact.get("key") or ""
            key = self._normalize_fact_key(raw_key)
            value = self._normalize_fact_value(fact.get("value"))
            if not key or not value:
                continue

            category = (fact.get("category") or "other").strip().lower()
            category = category.replace("-", "_").replace(" ", "_")
            category = "_".join(c for c in category.split("_") if c)
            if category not in self.STANDARDIZED_CATEGORIES:
                # Infer category from known keys when the model mislabels
                if key in ("full_name", "preferred_name", "name", "location", "email", "phone", "company"):
                    category = "personal_details"
                elif key.startswith("manager") or key.endswith("_colleague") or key in (
                    "hr_contact",
                    "skip_manager_name",
                    "team_lead",
                ):
                    category = "work_contacts"
                elif key in ("role", "title", "department", "team"):
                    category = "personal_details"
                else:
                    category = "other"

            by_key[key] = {
                "key": key,
                "value": value,
                "category": category,
            }

        # For projects, ensure keys are namespaced so they never collide with
        # identity keys like "role" or "name".
        finalized: List[Dict[str, str]] = []
        for item in by_key.values():
            if item["category"] == "projects" and not item["key"].startswith("project_"):
                item = {
                    **item,
                    "key": f"project_{item['key']}"[:128],
                }
            finalized.append(item)
        return finalized

    async def _ensure_persona(self, cursor: Any, login_id: str) -> str:
        """Get or create the persona row for a login_id (1:1 mapping)."""
        return str(self._ensure_persona_sync(cursor, login_id))

    async def get_persona_facts(
        self, login_id: str, limit: int = 30
    ) -> List[Dict[str, str]]:
        """Fetch a user's durable persona facts (name, role, preferences, ...).

        Single indexed query on EM_PERSONA_FACTS.LOGIN_ID (denormalized, no join
        with EM_USER_PERSONA needed) — kept cheap since this is fetched on every
        chat turn regardless of query topic.

        Args:
            login_id: User login identifier
            limit: Maximum number of facts to return

        Returns:
            List of {"key": str, "value": str, "category": str}
        """
        if not self._connected:
            return []

        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT FACT_KEY, FACT_VALUE, CATEGORY
                    FROM {self.PERSONA_FACTS_TABLE}
                    WHERE LOGIN_ID = :login_id
                    ORDER BY UPDATED_AT DESC
                    FETCH FIRST :limit ROWS ONLY
                    """,
                    {"login_id": login_id, "limit": limit},
                )
                facts = [
                    {"key": row[0], "value": row[1], "category": row[2]}
                    for row in cursor.fetchall()
                    if row[0] and row[1] and str(row[1]).strip()
                ]

                # Keep every precise key (name, manager_name, …). Do NOT collapse
                # to one row per category — that destroyed personalization.
                return facts[:limit]

            except Exception as exc:
                logger.warning(
                    "Failed to fetch persona facts for login=%s: %s",
                    login_id,
                    exc,
                )
                return []

    def _ensure_all_categories(
        self, facts: List[Dict[str, str]]
    ) -> List[Dict[str, str]]:
        """Legacy helper — returns non-empty facts only (no category collapsing).

        Kept for callers/tests that still reference it. Empty placeholder
        categories are intentionally NOT injected anymore.
        """
        return [
            f for f in (facts or [])
            if (f.get("key") or "").strip() and str(f.get("value") or "").strip()
        ]

    async def touch_conversation(
        self, conversation_id: str, login_id: str, timestamp_ms: int, strict: bool = False
    ) -> None:
        """Record conversation activity for the idle-consolidation sweep.

        Cheap MERGE, called once per turn from the synchronous ingest path.
        Does not raise - a missed activity update just means this turn's
        conversation is picked up on the next one instead. strict=True
        raises OracleDALError instead (the write is then retried, see
        oracle_retry_queue.py). The activity time never moves back, so a
        retried older turn cannot hide newer ones.
        """
        if not self._connected:
            if strict:
                raise OracleDALError("Oracle connection not available")
            return
        try:
            async with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    f"""
                    MERGE INTO {self.CONVERSATION_STATE_TABLE} dst
                    USING (SELECT 1 FROM DUAL)
                    ON (dst.CONVERSATION_ID = :conversation_id)
                    WHEN MATCHED THEN
                        UPDATE SET dst.LAST_MESSAGE_TIMESTAMP_MS =
                                       GREATEST(NVL(dst.LAST_MESSAGE_TIMESTAMP_MS, 0), :timestamp_ms),
                                   dst.UPDATED_AT = SYSTIMESTAMP,
                                   -- a new turn needs a new conversation summary
                                   dst.CONSOLIDATED_AT = NULL
                    WHEN NOT MATCHED THEN
                        INSERT (CONVERSATION_ID, LOGIN_ID, LAST_MESSAGE_TIMESTAMP_MS,
                                CREATED_AT, UPDATED_AT)
                        VALUES (:conversation_id, :login_id, :timestamp_ms,
                                SYSTIMESTAMP, SYSTIMESTAMP)
                    """,
                    {
                        "conversation_id": conversation_id,
                        "login_id": login_id,
                        "timestamp_ms": timestamp_ms,
                    },
                )
        except Exception as exc:
            logger.warning(
                "Failed to touch conversation state for conversation=%s: %s",
                conversation_id,
                exc,
            )
            if strict:
                raise OracleDALError(f"touch_conversation failed: {exc}") from exc

    async def get_idle_unconsolidated_conversations(
        self, idle_cutoff_ms: int, limit: int = 20
    ) -> List[Dict[str, Any]]:
        """Find conversations idle since idle_cutoff_ms that need (re-)consolidation.

        A conversation qualifies when its last turn is older than the cutoff
        AND it has either never been consolidated, or new turns arrived after
        the last consolidation.
        """
        if not self._connected:
            return []
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT CONVERSATION_ID, LOGIN_ID, LAST_MESSAGE_TIMESTAMP_MS
                    FROM {self.CONVERSATION_STATE_TABLE}
                    WHERE LAST_MESSAGE_TIMESTAMP_MS < :idle_cutoff_ms
                    AND (CONSOLIDATED_AT IS NULL)
                    ORDER BY LAST_MESSAGE_TIMESTAMP_MS ASC
                    FETCH FIRST :limit ROWS ONLY
                    """,
                    {"idle_cutoff_ms": idle_cutoff_ms, "limit": limit},
                )
                return [
                    {
                        "conversation_id": row[0],
                        "login_id": row[1],
                        "last_turn_ts": row[2],
                    }
                    for row in cursor.fetchall()
                ]
            except Exception as exc:
                logger.warning(
                    "Failed to fetch idle conversations: %s", exc
                )
                return []

    async def mark_conversation_consolidated(
        self, conversation_id: str, consolidated_through_ts: int
    ) -> None:
        """Record that a conversation was consolidated through a given turn."""
        if not self._connected:
            return
        try:
            async with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    f"""
                    UPDATE {self.CONVERSATION_STATE_TABLE}
                    SET CONSOLIDATED_AT = SYSTIMESTAMP,
                        UPDATED_AT = SYSTIMESTAMP
                    WHERE CONVERSATION_ID = :conversation_id
                      -- not if a newer turn arrived while consolidating;
                      -- it stays eligible for the next sweep
                      AND LAST_MESSAGE_TIMESTAMP_MS <= :consolidated_through_ts
                    """,
                    {
                        "conversation_id": conversation_id,
                        "consolidated_through_ts": consolidated_through_ts,
                    },
                )
        except Exception as exc:
            logger.warning(
                "Failed to mark conversation %s consolidated: %s",
                conversation_id,
                exc,
            )

    async def delete_episodic_summaries_by_conversation(
        self, conversation_id: str, login_id: str
    ) -> int:
        """Delete existing episodic_summary rows for a conversation.

        Used when a consolidated, conversation-level summary supersedes the
        per-turn summaries generated while the conversation was active, so
        retrieval never surfaces redundant near-duplicate summaries for the
        same conversation.
        """
        if not self._connected:
            return 0
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    DELETE FROM {self.TABLE_NAME}
                    WHERE CONVERSATION_ID = :conversation_id
                    AND LOGIN_ID = :login_id
                    AND (
                        MEMORY_TYPE = 'episodic_summary'
                        -- rows from batch inserts that left MEMORY_TYPE NULL;
                        -- only episodic summaries are stored with ROLE system
                        OR (MEMORY_TYPE IS NULL AND ROLE = 'system')
                    )
                    """,
                    {"conversation_id": conversation_id, "login_id": login_id},
                )
                deleted = cursor.rowcount
                conn.commit()
                return deleted
            except Exception as exc:
                conn.rollback()
                logger.warning(
                    "Failed to delete prior episodic summaries for conversation=%s: %s",
                    conversation_id,
                    exc,
                )
                return 0

    async def delete_older_than(
        self,
        older_than_ms: int,
        memory_type: Optional[str] = None,
        login_id: Optional[str] = None,
    ) -> int:
        """Hard-delete memory rows older than a cutoff (stale-memory TTL/GC).

        Disabled by default at the config layer (memory_ttl_days=0) - this
        method itself has no default cutoff, callers must pass one.
        """
        if not self._connected:
            return 0
        conditions = ["TIMESTAMP_MS < :older_than_ms"]
        params: Dict[str, Any] = {"older_than_ms": older_than_ms}
        if memory_type:
            conditions.append("MEMORY_TYPE = :memory_type")
            params["memory_type"] = memory_type
        if login_id:
            conditions.append("LOGIN_ID = :login_id")
            params["login_id"] = login_id

        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    DELETE FROM {self.TABLE_NAME}
                    WHERE {' AND '.join(conditions)}
                    """,
                    params,
                )
                deleted = cursor.rowcount
                conn.commit()
                logger.info("TTL purge deleted %d stale memory rows", deleted)
                return deleted
            except Exception as exc:
                conn.rollback()
                logger.warning("TTL purge failed: %s", exc)
                return 0

    async def get_memories_by_conversation(
        self,
        conversation_id: str,
        login_id: str,
        limit: int = 50,
        after_timestamp_ms: Optional[int] = None,
    ) -> List[MemoryEntry]:
        """Retrieve memories for a conversation.

        Args:
            conversation_id: Conversation identifier
            login_id: User login identifier
            limit: Maximum number of memories to return
            after_timestamp_ms: Only rows with TIMESTAMP_MS after this

        Returns:
            List of memory entries
        """
        if not self._connected:
            return []

        params: Dict[str, Any] = {
            "conversation_id": conversation_id,
            "login_id": login_id,
            "limit": limit,
        }
        after_clause = ""
        if after_timestamp_ms:
            after_clause = "AND TIMESTAMP_MS > :after_timestamp_ms"
            params["after_timestamp_ms"] = int(after_timestamp_ms)

        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT MESSAGE_ID, CONVERSATION_ID, LOGIN_ID,
                           ROLE, EMBEDDING_TEXT, CONTENT, CONTENT_HASH,
                           MODEL_NAME, EMBEDDING_DIM, SEQUENCE_NO,
                           TIMESTAMP_MS, CREATED_AT, UPDATED_AT, MEMORY_TYPE
                    FROM {self.TABLE_NAME}
                    WHERE CONVERSATION_ID = :conversation_id
                    AND LOGIN_ID = :login_id
                    {after_clause}
                    -- The user and assistant rows of one turn share
                    -- TIMESTAMP_MS: put the question before the answer.
                    -- Older rows have no SEQUENCE_NO, hence the ROLE order.
                    ORDER BY TIMESTAMP_MS ASC,
                             CASE ROLE WHEN 'user' THEN 0
                                       WHEN 'assistant' THEN 1
                                       ELSE 2 END ASC,
                             SEQUENCE_NO ASC NULLS LAST,
                             CREATED_AT ASC
                    FETCH FIRST :limit ROWS ONLY
                    """,
                    params,
                )

                memories = []
                for row in cursor.fetchall():
                    memories.append(
                        MemoryEntry(
                            message_id=row[0],
                            conversation_id=row[1],
                            login_id=row[2],
                            role=row[3],
                            embedding_text=row[4],
                            content=row[5],
                            content_hash=row[6],
                            model_name=row[7],
                            embedding_dim=row[8],
                            sequence_no=row[9],
                            timestamp_ms=row[10],
                            created_at=row[11],
                            updated_at=row[12],
                            memory_type=row[13] or "turn",
                        )
                    )

                return memories
            except Exception as exc:
                logger.error(
                    "Failed to retrieve memories: %s", exc
                )
                return []

    async def search_turns_by_keywords(
        self,
        login_id: str,
        keywords: List[str],
        limit: int = 100,
    ) -> Optional[List[Dict[str, Any]]]:
        """The user's raw turns whose text contains any keyword, newest first.

        For the past-conversation search: each result is one whole turn,
        {"conversation_id", "ts", "user", "assistant"}, for at most `limit`
        turns that contain a keyword in the question or the answer (plain
        substring match; the caller ranks them by whole words). Only rows of
        login_id. None when the query fails.
        """
        if not self._connected or not keywords:
            return [] if self._connected else None
        params: Dict[str, Any] = {"login_id": login_id, "limit": int(limit)}
        conditions = []
        for number, keyword in enumerate(keywords):
            params[f"k{number}"] = keyword.lower()
            conditions.append(f"DBMS_LOB.INSTR(LOWER(CONTENT), :k{number}) > 0")
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT CONVERSATION_ID, TIMESTAMP_MS, ROLE, CONTENT
                    FROM {self.TABLE_NAME}
                    WHERE LOGIN_ID = :login_id
                    AND ROLE IN ('user', 'assistant')
                    AND (CONVERSATION_ID, TIMESTAMP_MS) IN (
                        SELECT CONVERSATION_ID, TIMESTAMP_MS FROM (
                            SELECT DISTINCT CONVERSATION_ID, TIMESTAMP_MS
                            FROM {self.TABLE_NAME}
                            WHERE LOGIN_ID = :login_id
                            AND ROLE IN ('user', 'assistant')
                            AND ({" OR ".join(conditions)})
                            ORDER BY TIMESTAMP_MS DESC
                            FETCH FIRST :limit ROWS ONLY
                        )
                    )
                    ORDER BY TIMESTAMP_MS DESC
                    """,
                    params,
                )
                turns: Dict[tuple, Dict[str, Any]] = {}
                for conversation_id, ts, role, content in cursor.fetchall():
                    if hasattr(content, "read"):
                        content = content.read()
                    turn = turns.setdefault(
                        (conversation_id, ts),
                        {"conversation_id": conversation_id, "ts": int(ts or 0),
                         "user": "", "assistant": ""},
                    )
                    text = str(content or "").strip()
                    if text and not turn[role]:
                        turn[role] = text
                return list(turns.values())
            except Exception as exc:
                logger.error("Keyword search of raw turns failed: %s", exc)
                return None

    async def get_memories_by_login(
        self,
        login_id: str,
        exclude_conversation_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[MemoryEntry]:
        """Retrieve all memories for a user.
        
        Args:
            login_id: User login identifier
            exclude_conversation_id: Conversation to exclude
            limit: Maximum number of memories to return
            
        Returns:
            List of memory entries
        """
        if not self._connected:
            return []
        
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                if exclude_conversation_id:
                    cursor.execute(
                        f"""
                        SELECT MESSAGE_ID, CONVERSATION_ID, LOGIN_ID,
                               ROLE, EMBEDDING_TEXT, CONTENT, CREATED_AT
                        FROM {self.TABLE_NAME}
                        WHERE LOGIN_ID = :login_id
                        AND CONVERSATION_ID != :exclude_conversation_id
                        ORDER BY CREATED_AT DESC
                        FETCH FIRST :limit ROWS ONLY
                        """,
                        {
                            "login_id": login_id,
                            "exclude_conversation_id": exclude_conversation_id,
                            "limit": limit,
                        },
                    )
                else:
                    cursor.execute(
                        f"""
                        SELECT MESSAGE_ID, CONVERSATION_ID, LOGIN_ID,
                               ROLE, EMBEDDING_TEXT, CONTENT, CREATED_AT
                        FROM {self.TABLE_NAME}
                        WHERE LOGIN_ID = :login_id
                        ORDER BY CREATED_AT DESC
                        FETCH FIRST :limit ROWS ONLY
                        """,
                        {
                            "login_id": login_id,
                            "limit": limit,
                        },
                    )

                memories = []
                for row in cursor.fetchall():
                    memories.append(
                        MemoryEntry(
                            message_id=row[0],
                            conversation_id=row[1],
                            login_id=row[2],
                            role=row[3],
                            embedding_text=row[4],
                            content=row[5],
                            created_at=row[6],
                        )
                    )

                return memories
            except Exception as exc:
                logger.error(
                    "Failed to retrieve memories: %s", exc
                )
                return []
    
    async def get_persona_facts_from_summary(
        self, login_id: str
    ) -> List[Dict[str, str]]:
        """Flatten the latest EM_USER_SUMMARY JSON into persona facts.

        Returns an empty list when Oracle is down, the user has no row, or
        the JSON cannot be parsed. Chat must continue either way.
        """
       
        local = self._local_sqlite()
        if local is not None:
            return local.get_persona_facts(login_id)

        if not self._connected:
            return []

        async with self._get_connection() as conn:
            cursor = conn.cursor()
           
            try:
                # LOGIN_ID is bound, never formatted into the SQL text.
                cursor.execute(
                    f"""
                    SELECT SUMMARY_JSON, SUMMARY_TEXT
                    FROM {self.SUMMARY_TABLE}
                    WHERE LOGIN_ID = :login_id
                    AND VERSION_NUMBER = (
                        SELECT MAX(VERSION_NUMBER)
                        FROM {self.SUMMARY_TABLE}
                        WHERE LOGIN_ID = :login_id
                    )
                    """,
                    {"login_id": login_id},
                )
                row = cursor.fetchone()
                if not row:
                    return []
                value = row[0]
                source_type = type(value).__name__
                if hasattr(value, "read"):
                    value = value.read()
                try:
                    if isinstance(value, dict):
                        summary_data = value
                    elif isinstance(value, (str, bytes, bytearray)) and value:
                        summary_data = json.loads(value)
                    else:
                        summary_data = None
                    facts = (
                        _persona_facts_from_summary_row(summary_data)
                        if isinstance(summary_data, dict) else []
                    )
                except (json.JSONDecodeError, UnicodeDecodeError):
                    logger.warning(
                        "Invalid SUMMARY_JSON for login=%s type=%s; checking SUMMARY_TEXT",
                        login_id, source_type,
                    )
                    facts = []
                if facts:
                    logger.info(
                        "[PERSONA FACTS] source=SUMMARY_JSON login=%s type=%s count=%d",
                        login_id, source_type, len(facts),
                    )
                    return facts
                summary_text = _read_db_text(row[1]).strip()
                if summary_text:
                    logger.info("[PERSONA FACTS] source=SUMMARY_TEXT login=%s count=1", login_id)
                    return [{"key": "user_summary", "value": summary_text, "category": "personal_details"}]
                logger.warning("EM_USER_SUMMARY has no usable profile for login=%s type=%s", login_id, source_type)
                return []
            except Exception as exc:
                logger.warning(
                    "Failed to fetch persona facts from summary for login=%s: %s",
                    login_id,
                    exc,
                )
                return []
        logger.info('BYE@@@#')

    async def get_user_summary_json(self, login_id: str) -> Optional[Dict[str, Any]]:
        """Return the latest SUMMARY_JSON object, or None when it is missing."""
        local = self._local_sqlite()
        if local is not None:
            return local.get_user_summary_json(login_id)

        if not self._connected:
            return None
        logger.info(f"""
                    SELECT SUMMARY_JSON
                    FROM {self.SUMMARY_TABLE}
                    WHERE LOGIN_ID = :login_id
                    AND VERSION_NUMBER = (
                        SELECT MAX(VERSION_NUMBER)
                        FROM {self.SUMMARY_TABLE}
                        WHERE LOGIN_ID = :login_id
                    )
                    """,
                    {"login_id": login_id})
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT SUMMARY_JSON
                    FROM {self.SUMMARY_TABLE}
                    WHERE LOGIN_ID = :login_id
                    AND VERSION_NUMBER = (
                        SELECT MAX(VERSION_NUMBER)
                        FROM {self.SUMMARY_TABLE}
                        WHERE LOGIN_ID = :login_id
                    )
                    """,
                    {"login_id": login_id},
                )
                row = cursor.fetchone()
                if not row:
                    return None

                return _read_summary_json(row[0])
            except json.JSONDecodeError:
                logger.warning(
                    "Failed to parse SUMMARY_JSON for login=%s", login_id
                )
                raise
            except Exception as exc:
                logger.warning(
                    "Failed to fetch user summary JSON for login=%s: %s",
                    login_id,
                    exc,
                )
                raise

    async def upsert_user_summary(
        self,
        login_id: str,
        summary_json: Dict[str, Any],
        summary_text: str,
        strict: bool = False,
    ) -> bool:
        """Insert once, then update the existing EM_USER_SUMMARY row.

        EM_USER_SUMMARY is a current-profile table: each login has one active
        row.  Existing duplicate rows from the previous append-only behavior
        are not removed here; the latest row is updated until a data migration
        consolidates those historical duplicates.

        A failure returns False; strict=True raises OracleDALError instead,
        wrapping the driver error, so the caller can tell an unreachable
        Oracle (retried, see oracle_retry_queue.py) from a rejected write.
        """
        local = self._local_sqlite()
        if local is not None:
            return local.upsert_user_summary(
                login_id=login_id,
                summary_json=summary_json,
                summary_text=summary_text,
            )

        if not self._connected:
            logger.warning(
                "upsert_user_summary skipped: Oracle not connected (login=%s)",
                login_id,
            )
            if strict:
                raise OracleDALError("Oracle connection not available")
            return False

        json_str = json.dumps(summary_json, ensure_ascii=False)
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT VERSION_NUMBER, SUMMARY_JSON, SUMMARY_TEXT
                    FROM {self.SUMMARY_TABLE}
                    WHERE LOGIN_ID = :login_id
                    AND VERSION_NUMBER = (
                        SELECT MAX(VERSION_NUMBER)
                        FROM {self.SUMMARY_TABLE}
                        WHERE LOGIN_ID = :login_id
                    )
                    FOR UPDATE
                    """,
                    {"login_id": login_id},
                )
                existing = cursor.fetchone()
                if existing:
                    existing_summary = _read_summary_json(existing[1])

                    existing_text = str(existing[2] or "")
                    if existing_summary == summary_json and existing_text == summary_text:
                        logger.info(
                            "upsert_user_summary: SKIPPED unchanged summary for login=%s",
                            login_id,
                        )
                        return True

                    cursor.execute(
                        f"""
                        UPDATE {self.SUMMARY_TABLE}
                        SET SUMMARY_JSON = :summary_json,
                            SUMMARY_TEXT = :summary_text,
                            SCHEMA_NUMBER = 1,
                            UPDATED_AT = SYSTIMESTAMP
                        WHERE LOGIN_ID = :login_id
                          AND VERSION_NUMBER = :version_number
                        """,
                        {
                            "summary_json": json_str,
                            "summary_text": summary_text,
                            "login_id": login_id,
                            "version_number": int(existing[0]),
                        },
                    )
                    logger.info(
                        "upsert_user_summary: UPDATED existing row version %d for login=%s",
                        int(existing[0]),
                        login_id,
                    )
                else:
                    cursor.execute(
                        f"""
                        INSERT INTO {self.SUMMARY_TABLE}
                            (SUMMARY_JSON, SUMMARY_TEXT, VERSION_NUMBER,
                             SCHEMA_NUMBER, CREATED_AT, UPDATED_AT, LOGIN_ID)
                        VALUES
                            (:summary_json, :summary_text, 1,
                             1, SYSTIMESTAMP, SYSTIMESTAMP, :login_id)
                        """,
                        {
                            "summary_json": json_str,
                            "summary_text": summary_text,
                            "login_id": login_id,
                        },
                    )
                    logger.info(
                        "upsert_user_summary: INSERTED first version for login=%s",
                        login_id,
                    )
                return True
            except Exception as exc:
                conn.rollback()
                logger.error(
                    "upsert_user_summary failed for login=%s: %s",
                    login_id,
                    exc,
                    exc_info=True,
                )
                if strict:
                    raise OracleDALError(f"upsert_user_summary failed: {exc}") from exc
                return False

    # ------------------------------------------------------------------
    # Fenced EM_USER_SUMMARY access for the hybrid profile store
    # (summary_store.py). The fence is a token derived from the current
    # row; a write succeeds only if the row still has the token the writer
    # read before taking its Redis snapshot, so a writer whose lock expired
    # can never replace a newer profile. No schema change is needed.
    # These run in a worker thread so they do not block the event loop.
    # ------------------------------------------------------------------

    SUMMARY_WRITE_WRITTEN = "written"
    SUMMARY_WRITE_UNCHANGED = "unchanged"
    SUMMARY_WRITE_CONFLICT = "conflict"

    @staticmethod
    def _summary_fence(row: Any) -> str:
        """Token for (VERSION_NUMBER, SUMMARY_JSON, SUMMARY_TEXT, UPDATED_AT)."""
        updated_at = row[3]
        stamp = updated_at.isoformat() if hasattr(updated_at, "isoformat") else str(updated_at)
        canonical_json = json.dumps(
            _read_summary_json(row[1]),
            sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
        )
        digest = hashlib.sha256()
        for part in (str(row[0]), canonical_json, _read_db_text(row[2]), stamp):
            digest.update(part.encode("utf-8"))
            digest.update(b"\x00")
        return digest.hexdigest()

    def _summary_row_sql(self, for_update: bool) -> str:
        return f"""
            SELECT VERSION_NUMBER, SUMMARY_JSON, SUMMARY_TEXT, UPDATED_AT
            FROM {self.SUMMARY_TABLE}
            WHERE LOGIN_ID = :login_id
            AND VERSION_NUMBER = (
                SELECT MAX(VERSION_NUMBER)
                FROM {self.SUMMARY_TABLE}
                WHERE LOGIN_ID = :login_id
            )
            {"FOR UPDATE" if for_update else ""}
            """

    def _run_summary_tx(self, work: Any) -> Any:
        """Run work(cursor) in one transaction on a pooled connection."""
        if not self._pool or not self._connected:
            raise OracleDALError("Oracle connection not available")
        conn = self._pool.acquire()
        try:
            result = work(conn.cursor())
            conn.commit()
            return result
        except Exception:
            conn.rollback()
            raise
        finally:
            self._pool.release(conn)

    async def get_user_summary_state(
        self, login_id: str
    ) -> "tuple[Optional[Dict[str, Any]], Optional[str]]":
        """Return (summary, fence) for the latest row.

        (None, None): no row. (None, fence): a row with SQL NULL JSON.
        Raises when Oracle is unavailable, the query fails or SUMMARY_JSON
        is not a valid JSON object, so a failure is never a missing profile.
        """
        def work(cursor: Any) -> "tuple[Optional[Dict[str, Any]], Optional[str]]":
            cursor.execute(self._summary_row_sql(for_update=False), {"login_id": login_id})
            row = cursor.fetchone()
            if not row:
                return None, None
            fence = self._summary_fence(row)
            return _read_summary_json(row[1]), fence

        return await asyncio.to_thread(self._run_summary_tx, work)

    async def get_user_summary_fence(self, login_id: str) -> Optional[str]:
        """Fence token of the latest row, or None when there is no row.

        Raises on read failure or invalid SUMMARY_JSON.
        """
        def work(cursor: Any) -> Optional[str]:
            cursor.execute(self._summary_row_sql(for_update=False), {"login_id": login_id})
            row = cursor.fetchone()
            return self._summary_fence(row) if row else None

        return await asyncio.to_thread(self._run_summary_tx, work)

    async def write_user_summary_fenced(
        self,
        login_id: str,
        summary_json: Dict[str, Any],
        summary_text: str,
        expected_fence: Optional[str],
    ) -> str:
        """Write the profile only if the row still matches expected_fence.

        expected_fence None means "no row yet": the row is inserted only if
        none exists. Returns SUMMARY_WRITE_WRITTEN, SUMMARY_WRITE_UNCHANGED
        (same content already stored) or SUMMARY_WRITE_CONFLICT (someone
        wrote first; nothing changed). Raises on failure, after rollback.
        The existing row is updated in place like upsert_user_summary.
        """
        json_str = json.dumps(summary_json, ensure_ascii=False)

        def work(cursor: Any) -> str:
            cursor.execute(self._summary_row_sql(for_update=True), {"login_id": login_id})
            row = cursor.fetchone()
            if row is None:
                if expected_fence is not None:
                    return self.SUMMARY_WRITE_CONFLICT
                cursor.execute(
                    f"""
                    INSERT INTO {self.SUMMARY_TABLE}
                        (SUMMARY_JSON, SUMMARY_TEXT, VERSION_NUMBER,
                         SCHEMA_NUMBER, CREATED_AT, UPDATED_AT, LOGIN_ID)
                    SELECT :summary_json, :summary_text, 1,
                           1, SYSTIMESTAMP, SYSTIMESTAMP, :login_id
                    FROM DUAL
                    WHERE NOT EXISTS (
                        SELECT 1 FROM {self.SUMMARY_TABLE} WHERE LOGIN_ID = :login_id
                    )
                    """,
                    {
                        "summary_json": json_str,
                        "summary_text": summary_text,
                        "login_id": login_id,
                    },
                )
                if not cursor.rowcount:
                    return self.SUMMARY_WRITE_CONFLICT
                return self.SUMMARY_WRITE_WRITTEN

            if self._summary_fence(row) != expected_fence:
                return self.SUMMARY_WRITE_CONFLICT
            stored = _read_summary_json(row[1])
            if stored == summary_json and _read_db_text(row[2]) == summary_text:
                return self.SUMMARY_WRITE_UNCHANGED
            cursor.execute(
                f"""
                UPDATE {self.SUMMARY_TABLE}
                SET SUMMARY_JSON = :summary_json,
                    SUMMARY_TEXT = :summary_text,
                    SCHEMA_NUMBER = 1,
                    UPDATED_AT = SYSTIMESTAMP
                WHERE LOGIN_ID = :login_id
                  AND VERSION_NUMBER = :version_number
                """,
                {
                    "summary_json": json_str,
                    "summary_text": summary_text,
                    "login_id": login_id,
                    "version_number": int(row[0]),
                },
            )
            return self.SUMMARY_WRITE_WRITTEN

        try:
            outcome = await asyncio.to_thread(self._run_summary_tx, work)
        except Exception as exc:
            logger.error(
                "write_user_summary_fenced failed for login=%s: %s", login_id, exc
            )
            raise
        logger.info("write_user_summary_fenced: %s for login=%s", outcome, login_id)
        return outcome

    # ------------------------------------------------------------------
    # EM_EPISODIC_SUMMARIES access for the hybrid conversation-summary
    # store (conversation_summary_store.py). The fence is the row's
    # (VERSION_NUMBER, UPDATED_AT), which every write changes. Reads raise
    # on failure, so a failure is never taken for "no summaries".
    # ------------------------------------------------------------------

    CONVERSATION_SUMMARY_SUPERSEDED = "superseded"

    @staticmethod
    def _conversation_summary_fence(version: Any, updated_at: Any) -> str:
        stamp = updated_at.isoformat() if hasattr(updated_at, "isoformat") else str(updated_at)
        return f"{version}|{stamp}"

    @staticmethod
    def _conversation_summary_meta(value: Any) -> Dict[str, Any]:
        if isinstance(value, dict):  # native JSON column
            return value
        text = _read_db_text(value).strip()
        if not text:
            return {}
        try:
            data = json.loads(text)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _conversation_summary_select(self, where: str, tail: str = "") -> str:
        return f"""
            SELECT e.CONVERSATION_ID, e.SUMMARY_TEXT, e.SUMMARY_JSON,
                   e.VERSION_NUMBER, e.UPDATED_AT, s.LAST_MESSAGE_TIMESTAMP_MS
            FROM {self.EPISODIC_SUMMARIES_TABLE} e
            LEFT JOIN {self.CONVERSATION_STATE_TABLE} s
              ON s.CONVERSATION_ID = e.CONVERSATION_ID
             AND s.LOGIN_ID = e.LOGIN_ID
            WHERE e.LOGIN_ID = :login_id
              AND e.SUMMARY_TEXT IS NOT NULL
              {where}
            {tail}
            """

    def _conversation_summary_row(self, row: Any) -> Dict[str, Any]:
        meta = self._conversation_summary_meta(row[2])

        def as_int(value: Any, default: int = 0) -> int:
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        updated_ms = 0
        if hasattr(row[4], "timestamp"):
            try:
                updated_ms = int(row[4].timestamp() * 1000)
            except (OverflowError, OSError, TypeError, ValueError):
                pass
        through = as_int(meta.get("consolidated_through_ts_ms"))
        activity = as_int(row[5], 0) or through or updated_ms
        return {
            "conversation_id": str(row[0] or "").strip(),
            "summary": _read_db_text(row[1]).strip(),
            "topic": (str(meta.get("topic") or "").strip() or None),
            "source_turn_count": as_int(meta.get("source_turn_count")),
            "consolidated_through_ts_ms": through,
            "summary_timestamp_ms": as_int(meta.get("summary_timestamp_ms"), updated_ms),
            "model_name": meta.get("model_name"),
            "activity_ms": activity,
            "fence": self._conversation_summary_fence(row[3], row[4]),
        }

    async def list_recent_conversation_summary_states(
        self, login_id: str, limit: int
    ) -> List[Dict[str, Any]]:
        """The user's latest summaries, most recent conversation activity first."""
        sql = self._conversation_summary_select(
            "",
            """ORDER BY s.LAST_MESSAGE_TIMESTAMP_MS DESC NULLS LAST, e.UPDATED_AT DESC
            FETCH FIRST :limit ROWS ONLY""",
        )

        def work(cursor: Any) -> List[Dict[str, Any]]:
            cursor.execute(sql, {"login_id": login_id, "limit": max(1, int(limit))})
            rows = [self._conversation_summary_row(row) for row in cursor.fetchall()]
            return [r for r in rows if r["conversation_id"] and r["summary"]]

        return await asyncio.to_thread(self._run_summary_tx, work)

    async def get_conversation_summary_state(
        self, login_id: str, conversation_id: str
    ) -> Optional[Dict[str, Any]]:
        """One summary of this user's conversation, or None."""
        sql = self._conversation_summary_select("AND e.CONVERSATION_ID = :conversation_id")

        def work(cursor: Any) -> Optional[Dict[str, Any]]:
            cursor.execute(sql, {"login_id": login_id, "conversation_id": conversation_id})
            row = cursor.fetchone()
            return self._conversation_summary_row(row) if row else None

        return await asyncio.to_thread(self._run_summary_tx, work)

    async def get_conversation_summary_fence(
        self, login_id: str, conversation_id: str
    ) -> Optional[str]:
        """Fence of the stored row, or None when there is no row."""
        def work(cursor: Any) -> Optional[str]:
            cursor.execute(
                f"""
                SELECT VERSION_NUMBER, UPDATED_AT
                FROM {self.EPISODIC_SUMMARIES_TABLE}
                WHERE LOGIN_ID = :login_id AND CONVERSATION_ID = :conversation_id
                """,
                {"login_id": login_id, "conversation_id": conversation_id},
            )
            row = cursor.fetchone()
            return self._conversation_summary_fence(row[0], row[1]) if row else None

        return await asyncio.to_thread(self._run_summary_tx, work)

    async def write_conversation_summary_fenced(
        self,
        login_id: str,
        conversation_id: str,
        record: Dict[str, Any],
        expected_fence: Optional[str],
    ) -> str:
        """Write one summary only if the row still matches expected_fence.

        expected_fence None means "no row yet". Returns SUMMARY_WRITE_WRITTEN,
        SUMMARY_WRITE_UNCHANGED, SUMMARY_WRITE_CONFLICT (row changed; nothing
        written) or CONVERSATION_SUMMARY_SUPERSEDED (the row was consolidated
        through a later turn; nothing written). Raises on failure, after
        rollback. Same columns and SUMMARY_JSON shape as
        upsert_conversation_summary.
        """
        summary_text = (record.get("summary") or "").strip()
        if not summary_text:
            raise OracleDALError("Conversation summary content is empty")
        through = int(record.get("consolidated_through_ts_ms") or 0)
        meta = {
            "topic": (record.get("topic") or "").strip() or None,
            "source_turn_count": int(record.get("source_turn_count") or 0),
            "consolidated_through_ts_ms": through,
            "summary_timestamp_ms": int(record.get("summary_timestamp_ms") or 0),
            "model_name": record.get("model_name"),
        }
        params = {
            "login_id": login_id,
            "conversation_id": conversation_id,
            "summary_text": summary_text,
            "summary_json": json.dumps(meta, ensure_ascii=False),
            "last_processed_seq": meta["source_turn_count"],
        }

        def write(cursor: Any, sql: str) -> None:
            cursor.setinputsizes(
                summary_text=oracledb.DB_TYPE_CLOB, summary_json=oracledb.DB_TYPE_CLOB
            )
            cursor.execute(sql, params)

        def work(cursor: Any) -> str:
            cursor.execute(
                f"""
                SELECT VERSION_NUMBER, UPDATED_AT, SUMMARY_JSON, SUMMARY_TEXT
                FROM {self.EPISODIC_SUMMARIES_TABLE}
                WHERE LOGIN_ID = :login_id AND CONVERSATION_ID = :conversation_id
                FOR UPDATE
                """,
                {"login_id": login_id, "conversation_id": conversation_id},
            )
            row = cursor.fetchone()
            if row is None:
                if expected_fence is not None:
                    return self.SUMMARY_WRITE_CONFLICT
                try:
                    write(cursor, f"""
                        INSERT INTO {self.EPISODIC_SUMMARIES_TABLE}
                            (LOGIN_ID, CONVERSATION_ID, SUMMARY_TEXT,
                             SUMMARY_JSON, VERSION_NUMBER, LAST_PROCESSED_SEQ,
                             CREATED_AT, UPDATED_AT)
                        VALUES
                            (:login_id, :conversation_id, :summary_text,
                             :summary_json, 1, :last_processed_seq,
                             SYSTIMESTAMP, SYSTIMESTAMP)""")
                except oracledb.IntegrityError:
                    return self.SUMMARY_WRITE_CONFLICT  # inserted concurrently
                return self.SUMMARY_WRITE_WRITTEN

            if self._conversation_summary_fence(row[0], row[1]) != expected_fence:
                return self.SUMMARY_WRITE_CONFLICT
            stored_meta = self._conversation_summary_meta(row[2])
            try:
                stored_through = int(stored_meta.get("consolidated_through_ts_ms") or 0)
            except (TypeError, ValueError):
                stored_through = 0
            if stored_through > through:
                return self.CONVERSATION_SUMMARY_SUPERSEDED
            if stored_meta == meta and _read_db_text(row[3]).strip() == summary_text:
                return self.SUMMARY_WRITE_UNCHANGED
            write(cursor, f"""
                UPDATE {self.EPISODIC_SUMMARIES_TABLE}
                SET SUMMARY_TEXT = :summary_text,
                    SUMMARY_JSON = :summary_json,
                    LAST_PROCESSED_SEQ = :last_processed_seq,
                    VERSION_NUMBER = NVL(VERSION_NUMBER, 0) + 1,
                    UPDATED_AT = SYSTIMESTAMP
                WHERE LOGIN_ID = :login_id
                  AND CONVERSATION_ID = :conversation_id""")
            return self.SUMMARY_WRITE_WRITTEN

        try:
            outcome = await asyncio.to_thread(self._run_summary_tx, work)
        except Exception as exc:
            logger.error(
                "write_conversation_summary_fenced failed for login=%s conversation=%s: %s",
                login_id, conversation_id, exc,
            )
            raise
        logger.info(
            "write_conversation_summary_fenced: %s for login=%s conversation=%s",
            outcome, login_id, conversation_id,
        )
        return outcome

    async def get_content_by_hash(
        self, content_hash: str, login_id: str
    ) -> Optional[str]:
        """Retrieve content by hash for deduplication check.
        
        Args:
            content_hash: SHA256 hash of content
            login_id: User login identifier
            
        Returns:
            Content string if found, None otherwise
        """
        if not self._connected:
            return None
        
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    SELECT CONTENT
                    FROM {self.TABLE_NAME}
                    WHERE CONTENT_HASH = :content_hash
                    AND LOGIN_ID = :login_id
                    FETCH FIRST 1 ROWS ONLY
                    """,
                    {
                        "content_hash": content_hash,
                        "login_id": login_id,
                    },
                )
                row = cursor.fetchone()
                return row[0] if row else None
            except Exception as exc:
                logger.error(
                    "Failed to get content by hash: %s", exc
                )
                return None
    
    async def delete_by_conversation(
        self, conversation_id: str, login_id: str
    ) -> int:
        """Delete all memories for a conversation.
        
        Args:
            conversation_id: Conversation to delete
            login_id: User login (for authorization)
            
        Returns:
            Number of rows deleted
        """
        if not self._connected:
            return 0
        
        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    DELETE FROM {self.TABLE_NAME}
                    WHERE CONVERSATION_ID = :conversation_id
                    AND LOGIN_ID = :login_id
                    """,
                    {
                        "conversation_id": conversation_id,
                        "login_id": login_id,
                    },
                )
                deleted = cursor.rowcount
                conn.commit()
                logger.info(
                    "Deleted %d memories for conversation %s",
                    deleted,
                    conversation_id,
                )
                return deleted
            except Exception as exc:
                conn.rollback()
                logger.error(
                    "Failed to delete memories: %s", exc
                )
                return 0
    
    async def delete_by_hash(
        self, content_hash: str, login_id: str
    ) -> int:
        """Delete memories by content hash.

        Args:
            content_hash: SHA256 hash of content
            login_id: User login (for authorization)

        Returns:
            Number of rows deleted
        """
        if not self._connected:
            return 0

        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    DELETE FROM {self.TABLE_NAME}
                    WHERE CONTENT_HASH = :content_hash
                    AND LOGIN_ID = :login_id
                    """,
                    {
                        "content_hash": content_hash,
                        "login_id": login_id,
                    },
                )
                deleted = cursor.rowcount
                conn.commit()
                return deleted
            except Exception as exc:
                conn.rollback()
                logger.error(
                    "Failed to delete by hash: %s", exc
                )
                return 0

    async def delete_raw_turns_by_conversation(
        self, conversation_id: str, login_id: str
    ) -> int:
        """Delete raw turns for a conversation after consolidation.

        This method deletes all raw turn entries (MEMORY_TYPE='turn') for a
        conversation after it has been consolidated. This helps reduce database
        storage by removing the raw turns while keeping the consolidated summary.

        Args:
            conversation_id: Conversation identifier
            login_id: User login identifier

        Returns:
            Number of raw turns deleted
        """
        if not self._connected:
            return 0

        async with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    f"""
                    DELETE FROM {self.TABLE_NAME}
                    WHERE CONVERSATION_ID = :conversation_id
                    AND LOGIN_ID = :login_id
                    AND (
                        MEMORY_TYPE = 'turn'
                        OR (MEMORY_TYPE IS NULL AND ROLE IN ('user', 'assistant'))
                    )
                    """,
                    {"conversation_id": conversation_id, "login_id": login_id},
                )
                deleted = cursor.rowcount
                conn.commit()
                logger.info(
                    "Deleted %d raw turns for conversation %s after consolidation",
                    deleted,
                    conversation_id,
                )
                return deleted
            except Exception as exc:
                conn.rollback()
                logger.warning(
                    "Failed to delete raw turns for conversation=%s: %s",
                    conversation_id,
                    exc,
                )
                return 0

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
