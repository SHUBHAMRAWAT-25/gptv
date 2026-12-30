"""OracleDAL: conversation turn rows (store, read, search, delete) and conversation bookkeeping.

Moved out of dal.py unchanged. OracleDAL inherits this class.
"""

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional
from app.features.memory.stores.dal_common import MemoryEntry, OracleDALError

# Same logger as dal.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.stores.dal")


class TurnRowsMixin:
    """Turn row methods of OracleDAL."""

    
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
    
    async def forget_conversation(self, login_id: str, conversation_id: str) -> None:
        """Delete a conversation's turns, summaries and state in one transaction.

        Raises on failure (nothing is then deleted).
        """
        def work(cursor: Any) -> None:
            for table in (self.TABLE_NAME, self.EPISODIC_SUMMARIES_TABLE, self.CONVERSATION_STATE_TABLE):
                cursor.execute(
                    f"DELETE FROM {table} WHERE LOGIN_ID = :login_id "
                    "AND CONVERSATION_ID = :conversation_id",
                    {"login_id": login_id, "conversation_id": conversation_id},
                )

        await asyncio.to_thread(self._run_summary_tx, work)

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
