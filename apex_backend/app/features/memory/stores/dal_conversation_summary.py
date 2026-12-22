"""OracleDAL: conversation summary rows.

Moved out of dal.py unchanged. OracleDAL inherits this class.
"""

import logging
import asyncio
import json
from typing import Any, Dict, List, Optional
import oracledb
from app.features.memory.stores.dal_common import OracleDALError, _read_db_text

# Same logger as dal.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.stores.dal")


class ConversationSummaryRowsMixin:
    """Conversation summary methods of OracleDAL."""

    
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
