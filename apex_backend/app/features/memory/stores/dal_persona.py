"""OracleDAL: persona fact rows.

Moved out of dal.py unchanged. OracleDAL inherits this class.
"""

import logging
import json
from typing import Any, Dict, List, Optional
from uuid import uuid4
import oracledb
from app.features.memory.stores.dal_common import (
    _FACT_KEY_CLEAN,
    _persona_facts_from_summary_row,
    OracleDALError,
    _read_db_text,
)

# Same logger as dal.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.stores.dal")


class PersonaRowsMixin:
    """Persona fact methods of OracleDAL."""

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
