"""OracleDAL: the user summary row (EM_USER_SUMMARY).

Moved out of dal.py unchanged. OracleDAL inherits this class.
"""

import logging
import asyncio
import hashlib
import json
from typing import Any, Dict, Optional
from app.features.memory.stores.dal_common import (
    OracleDALError,
    _read_db_text,
    _read_summary_json,
)

# Same logger as dal.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.stores.dal")


class UserSummaryRowsMixin:
    """User summary methods of OracleDAL."""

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
