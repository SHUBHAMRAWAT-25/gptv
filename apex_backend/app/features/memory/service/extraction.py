"""MemoryManager: pulling facts and summaries out of a turn with the LLM and storing them.

Moved out of manager.py unchanged. MemoryManager inherits this class.
"""

import logging
import asyncio
import json
import re
import time
from typing import Any, Dict, List, Optional
from uuid import uuid4
from app.features.memory.service.constants import (
    _TRIVIAL_TURN_PATTERN,
    _EXTRACTION_SYSTEM_PROMPT,
    _NAME_PATTERNS,
    _MANAGER_PATTERNS,
    _MANAGER_ROLE_PATTERN,
    _ROLE_COMPANY_PATTERNS,
    _LOCATION_PATTERN,
    _TEAM_PATTERN,
    _TEAMMATES_PATTERN,
    _DOB_PATTERN,
    _PROJECT_PATTERN,
)

# Same logger as manager.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.service.manager")


class ExtractionMixin:
    """Extraction methods of MemoryManager."""

    def _strip_model_thinking(self, raw: str) -> str:
        """Remove model chain-of-thought wrappers (e.g. Qwen think blocks)."""
        text = (raw or "").strip()
        if not text:
            return ""
        # Common wrappers: <think>...</think>, </think>, etc.
        text = re.sub(
            r"<think>.*?</think>",
            "",
            text,
            flags=re.IGNORECASE | re.DOTALL,
        )
        text = re.sub(
            r"</?think>",
            "",
            text,
            flags=re.IGNORECASE,
        )
        # If a closing think-like tag remains, keep only content after the last one
        close_match = None
        for m in re.finditer(r"</[^>]*think[^>]*>", text, flags=re.IGNORECASE):
            close_match = m
        if close_match:
            text = text[close_match.end():].strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text[:4].lower() == "json":
                text = text[4:]
            text = text.strip()
        return text.strip()

    def _parse_extraction_json(self, raw: str) -> Optional[Dict[str, Any]]:
        """Parse extraction JSON, tolerating thinking prose around it."""
        text = self._strip_model_thinking(raw)
        if not text:
            return None

        candidates: List[str] = [text]
        # Prefer the last balanced {...} object (models often put JSON at end)
        starts = [i for i, ch in enumerate(text) if ch == "{"]
        for start in reversed(starts):
            depth = 0
            in_str = False
            escape = False
            for i in range(start, len(text)):
                ch = text[i]
                if in_str:
                    if escape:
                        escape = False
                    elif ch == "\\":
                        escape = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        candidates.append(text[start : i + 1])
                        break
            if len(candidates) > 4:
                break

        for candidate in candidates:
            try:
                data = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and (
                "profile_facts" in data
                or "episodic_summary" in data
                or "topic" in data
            ):
                return {
                    "profile_facts": data.get("profile_facts") or [],
                    "episodic_summary": data.get("episodic_summary"),
                    "topic": data.get("topic"),
                }
        return None

    def _title_case_name(self, value: str) -> str:
        parts = [p for p in re.split(r"\s+", (value or "").strip()) if p]
        return " ".join(p[:1].upper() + p[1:] for p in parts)

    def _heuristic_persona_facts(self, human_message: str) -> List[Dict[str, str]]:
        """Regex fallback so persona facts still save when LLM JSON fails."""
        text = (human_message or "").strip()
        if not text or len(text) < 8:
            return []

        facts: Dict[str, Dict[str, str]] = {}

        def put(key: str, value: str, category: str) -> None:
            value = re.sub(r"\s+", " ", (value or "").strip(" .,;:"))
            if not key or not value or len(value) < 2:
                return
            # Skip obvious non-names
            if value.lower() in {"i", "my", "the", "a", "an", "and", "or"}:
                return
            facts[key] = {"key": key, "value": value, "category": category}

        for pat in _NAME_PATTERNS:
            m = pat.search(text)
            if m:
                put("full_name", self._title_case_name(m.group(1)), "personal_details")
                break

        for pat in _MANAGER_PATTERNS:
            m = pat.search(text)
            if m:
                put("manager_name", self._title_case_name(m.group(1)), "work_contacts")
                break

        m = _MANAGER_ROLE_PATTERN.search(text)
        if m:
            put("manager_role", m.group(1).strip(), "work_contacts")

        for pat in _ROLE_COMPANY_PATTERNS:
            m = pat.search(text)
            if m:
                put("company", m.group(1).strip(), "personal_details")
                put("role", m.group(2).strip(), "personal_details")
                break

        m = _LOCATION_PATTERN.search(text)
        if m:
            put("location", m.group(1).strip(), "personal_details")

        m = _TEAM_PATTERN.search(text)
        if m:
            put("team", f"{m.group(1).strip()} Team", "personal_details")

        m = _TEAMMATES_PATTERN.search(text)
        if m:
            for i, g in enumerate(m.groups(), 1):
                if not g:
                    continue
                first = re.split(r"\s+", g.strip())[0].lower()
                put(f"teammate_{first}", self._title_case_name(g), "work_contacts")

        m = _DOB_PATTERN.search(text)
        if m:
            put("date_of_birth", m.group(1).strip(), "personal_details")

        m = _PROJECT_PATTERN.search(text)
        if m:
            slug = re.sub(r"[^a-z0-9]+", "_", m.group(1).strip().lower()).strip("_")
            put(f"project_{slug or 'work'}", m.group(1).strip(), "projects")

        return list(facts.values())

    def _merge_profile_facts(
        self,
        primary: List[Dict[str, Any]],
        secondary: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Merge fact lists; primary wins on key conflicts."""
        merged: Dict[str, Dict[str, Any]] = {}
        for fact in secondary or []:
            key = str(fact.get("key") or "").strip()
            if key and fact.get("value"):
                merged[key] = fact
        for fact in primary or []:
            key = str(fact.get("key") or "").strip()
            if key and fact.get("value"):
                merged[key] = fact
        return list(merged.values())

    def _is_trivial_turn(self, human_message: str) -> bool:
        """Cheap heuristic: skip the extraction LLM call for greetings/acks.

        Never calls the LLM - pure regex/length check, so trivial turns cost
        nothing beyond the raw-turn Oracle write that already happened
        synchronously in ingest_turn().

        Modified to not skip messages that contain meaningful content after
        a greeting word.
        """
        text = (human_message or "").strip()
        if not text:
            return True

        # Check if the message matches a trivial pattern
        if not _TRIVIAL_TURN_PATTERN.match(text):
            return False

        # If it matches a trivial pattern, check if it's actually short enough
        # to be truly trivial (not a greeting + meaningful content)
        is_trivial = len(text) <= self.config.memory_trivial_turn_min_chars
        logger.info(
            "[TRIVIAL_TURN_CHECK] text='%s' matches pattern=%s, length=%d, min_chars=%d, is_trivial=%s",
            text[:100], _TRIVIAL_TURN_PATTERN.match(text) is not None, len(text),
            self.config.memory_trivial_turn_min_chars, is_trivial
        )
        return is_trivial

    async def _extract_memory(
        self, human_message: str, ai_message: str
    ) -> Optional[Dict[str, Any]]:
        """Extract durable facts + topic gist via LLM, with heuristic fallback.

        Always merges regex heuristics from the user message so persona facts
        are not lost when the chat model returns thinking prose instead of JSON.
        """
        max_chars = self.config.memory_extraction_max_chars
        human = (human_message or "")[:max_chars]
        ai = (ai_message or "")[:max_chars]
        heuristic_facts = self._heuristic_persona_facts(human)

        logger.info(
            "[EXTRACT_MEMORY] Starting LLM extraction - "
            "human_len=%d, ai_len=%d, max_chars=%d, heuristic_facts=%d",
            len(human), len(ai), max_chars, len(heuristic_facts),
        )

        messages = [
            {"role": "system", "content": _EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": f"User: {human}\nAssistant: {ai}"},
        ]

        data: Optional[Dict[str, Any]] = None
        try:
            from app.shared.llm import chat as llm_chat

            logger.info(
                "[EXTRACT_MEMORY] Calling LLM chat (temperature=0.0, max_tokens=1024)...",
            )
            raw = await asyncio.to_thread(llm_chat, messages, 0.0, 1024, call_site="memory_extract")
            logger.info(
                "[EXTRACT_MEMORY] LLM response received - raw_len=%d, raw_preview=%s",
                len(raw or ""),
                (raw or "")[:500],
            )
            data = self._parse_extraction_json(raw or "")
            if data is None:
                logger.error(
                    "[EXTRACT_MEMORY] JSON decode failed after cleanup - raw_response=%s",
                    (raw or "")[:1000],
                )
                # One short retry that forces JSON-only output
                retry_messages = messages + [
                    {
                        "role": "user",
                        "content": (
                            "Your previous reply was not valid JSON. "
                            "Reply with ONLY the JSON object now. No thinking."
                        ),
                    }
                ]
                raw_retry = await asyncio.to_thread(llm_chat, retry_messages, 0.0, 1024, call_site="memory_extract")
                data = self._parse_extraction_json(raw_retry or "")
                if data is None:
                    logger.error(
                        "[EXTRACT_MEMORY] Retry JSON parse also failed - raw=%s",
                        (raw_retry or "")[:500],
                    )
        except Exception as exc:
            logger.error(
                "[EXTRACT_MEMORY] Memory extraction LLM call failed: %s",
                exc,
                exc_info=True,
            )
            data = None

        if data is None:
            if not heuristic_facts:
                return None
            summary = human.strip()[:240] if len(human.strip()) >= 40 else None
            logger.info(
                "[EXTRACT_MEMORY] Using heuristic-only extraction - facts=%d",
                len(heuristic_facts),
            )
            return {
                "profile_facts": heuristic_facts,
                "episodic_summary": summary,
                "topic": "user introduction" if heuristic_facts else None,
            }

        profile_facts = self._merge_profile_facts(
            data.get("profile_facts") or [],
            heuristic_facts,
        )
        episodic_summary = data.get("episodic_summary")
        topic = data.get("topic")
        if not episodic_summary and heuristic_facts and len(human.strip()) >= 40:
            episodic_summary = human.strip()[:240]
            topic = topic or "user introduction"

        for i, fact in enumerate(profile_facts):
            logger.debug(
                "[EXTRACT_MEMORY_DEBUG] profile_fact #%d - key=%s, category=%s",
                i,
                str(fact.get("key", "N/A"))[:50],
                fact.get("category", "N/A"),
            )

        logger.info(
            "[EXTRACT_MEMORY] Extraction complete - "
            "profile_facts_count=%d, episodic_summary=%s, topic=%s",
            len(profile_facts),
            (episodic_summary or "NULL")[:200],
            topic,
        )

        return {
            "profile_facts": profile_facts,
            "episodic_summary": episodic_summary,
            "topic": topic,
        }

    async def _store_extraction(
        self,
        login_id: str,
        conversation_id: str,
        extraction: Dict[str, Any],
    ) -> None:
        """Persist extracted persona facts + one episodic summary embedding."""
        logger.info(
            "[STORE_EXTRACTION] START - login_id=%s, conversation_id=%s, "
            "extraction_keys=%s",
            login_id, conversation_id, list(extraction.keys()),
        )
        # profile_facts = extraction.get("profile_facts") or []
        # if profile_facts:
        #     logger.info(
        #         "[STORE_EXTRACTION] Storing profile_facts - login_id=%s, count=%d",
        #         login_id, len(profile_facts),
        #     )

        #     # PRIORITY 1: Always cache extracted facts in Redis immediately so
        #     # the next turn can use them even if Oracle insert fails.
        #     try:
        #         await self._store_persona_facts_in_redis(login_id, profile_facts)
        #         logger.info(
        #             "[STORE_EXTRACTION] Persona facts cached in Redis - "
        #             "login_id=%s, count=%d",
        #             login_id, len(profile_facts),
        #         )
        #     except Exception as exc:
        #         logger.warning(
        #             "[STORE_EXTRACTION] Redis cache failed (non-critical): %s", exc
        #         )

        #     # PRIORITY 2: Store in Oracle (persistent, authoritative)
        #     try:
        #         stored_count = await self.oracle_dal.upsert_persona_facts(login_id, profile_facts)
        #         logger.info(
        #             "[STORE_EXTRACTION] Profile facts stored in Oracle - login_id=%s, count=%d/%d",
        #             login_id, stored_count, len(profile_facts),
        #         )
        #         if stored_count < len(profile_facts):
        #             logger.warning(
        #                 "[STORE_EXTRACTION] Partial success storing persona facts - login_id=%s, stored=%d, total=%d",
        #                 login_id, stored_count, len(profile_facts),
        #             )
        #     except Exception as exc:
        #         logger.warning(
        #             "[STORE_EXTRACTION] Oracle storage failed - login_id=%s: %s",
        #             login_id, exc,
        #         )

        #     # PRIORITY 3: If Oracle has the full profile, refresh Redis from it
        #     try:
        #         refreshed = await self.oracle_dal.get_persona_facts(
        #             login_id=login_id,
        #             limit=self.config.memory_persona_max_facts,
        #         )
        #         if refreshed:
        #             await self._store_persona_facts_in_redis(login_id, refreshed)
        #             logger.info(
        #                 "[STORE_EXTRACTION] Persona facts Redis cache refreshed "
        #                 "from Oracle - login_id=%s, count=%d",
        #                 login_id, len(refreshed),
        #             )
        #     except Exception as exc:
        #         logger.debug(
        #             "[STORE_EXTRACTION] Redis cache refresh failed (non-critical): %s",
        #             exc,
        #         )
        # else:
        #     logger.info(
        #         "[STORE_EXTRACTION] No profile_facts to store - login_id=%s",
        #         login_id,
        #     )

        summary = extraction.get("episodic_summary")
        logger.info(
            "[STORE_EXTRACTION] Calling _upsert_episodic_summary - "
            "login_id=%s, summary_len=%d, summary_preview=%s",
            login_id, len(summary or ""), (summary or "")[:200],
        )
        await self._upsert_episodic_summary(
            login_id, conversation_id, summary or ""
        )
        logger.info(
            "[STORE_EXTRACTION] COMPLETED - login_id=%s, conversation_id=%s",
            login_id, conversation_id,
        )

    async def _upsert_episodic_summary(
        self,
        login_id: str,
        conversation_id: str,
        summary: str,
    ) -> Optional[str]:
        """Embed + store one episodic summary, skipping near-duplicate content.

        Shared by per-turn extraction and conversation-level consolidation.
        Before inserting, checks Qdrant for a near-identical existing summary
        for this user (semantic de-duplication) - skips the insert
        if one is found, so retrieval never accumulates redundant points for
        the same recurring topic.

        Stores in Qdrant first (primary), then Oracle (secondary).

        Returns the stored message_id, or None if skipped/failed.
        """
        logger.info(
            "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY START ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "summary_length": len(summary or ""),
                "summary_preview": (summary or "")[:200]
            }
        )

        summary = (summary or "").strip()
        if not summary:
            logger.info(
                "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY SKIPPED (empty summary) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return None

        try:
            vector = await self.embeddings_client.generate_embedding(summary)
            logger.info(
                "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 1/4: EMBEDDING GENERATED ===",
                extra={
                    "login_id": login_id,
                    "vector_dimension": len(vector)
                }
            )
        except Exception as exc:
            logger.warning(
                "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 1/4 FAILED: EMBEDDING GENERATION FAILED ===",
                extra={
                    "login_id": login_id,
                    "error": str(exc),
                    "exception_type": type(exc).__name__
                },
                exc_info=True
            )
            return None

        if self.config.memory_semantic_dedup_enabled and self.qdrant_client:
            try:
                logger.info(
                    "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 2/4: CHECKING SEMANTIC DEDUP ===",
                    extra={
                        "login_id": login_id,
                        "similarity_threshold": self.config.memory_dedup_similarity_threshold
                    }
                )
                duplicate_id = await self.qdrant_client.find_near_duplicate(
                    vector=vector,
                    login_id=login_id,
                    similarity_threshold=self.config.memory_dedup_similarity_threshold,
                )
                if duplicate_id:
                    logger.info(
                        "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY SKIPPED (near-duplicate found) ===",
                        extra={
                            "login_id": login_id,
                            "duplicate_message_id": duplicate_id
                        }
                    )
                    return None
                logger.info(
                    "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 2/4 PASSED: NO SEMANTIC DUPLICATE ===",
                    extra={
                        "login_id": login_id
                    }
                )
            except Exception as exc:
                logger.debug(
                    "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 2/4 FAILED: SEMANTIC DEDUP CHECK FAILED ===",
                    extra={
                        "login_id": login_id,
                        "error": str(exc),
                        "exception_type": type(exc).__name__
                    }
                )

        message_id = str(uuid4())
        logger.info(
            "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 3/4: ATTEMPTING ORACLE STORAGE ===",
            extra={
                "login_id": login_id,
                "message_id": message_id
            }
        )
        # Store in Qdrant first (PRIMARY STORAGE)
        if self.qdrant_client:
            logger.info(
                "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 3/4: ATTEMPTING QDRANT UPSERT (PRIMARY) ===",
                extra={
                    "login_id": login_id,
                    "message_id": message_id
                }
            )
            try:
                await self.qdrant_client.upsert_memory(
                    message_id=message_id,
                    conversation_id=conversation_id,
                    login_id=login_id,
                    role="system",
                    content=summary,
                    vector=vector,
                    timestamp_ms=int(time.time() * 1000),
                    memory_type="episodic_summary",
                )
                logger.info(
                    "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 3/4 PASSED: QDRANT UPSERT SUCCESSFUL ===",
                    extra={
                        "login_id": login_id,
                        "message_id": message_id
                    }
                )
            except Exception as exc:
                logger.error(
                    "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 3/4 FAILED: QDRANT UPSERT FAILED ===",
                    extra={
                        "login_id": login_id,
                        "error": str(exc),
                        "exception_type": type(exc).__name__
                    },
                    exc_info=True
                )
                return None  # Fail if primary storage fails

        # Store in Oracle (SECONDARY STORAGE). If Oracle cannot be reached,
        # the copy is queued with its id and time and written once it is back.
        oracle_entry = {
            "message_id": message_id,
            "conversation_id": conversation_id,
            "login_id": login_id,
            "content": summary,
            "embedding_dim": len(vector),
            "timestamp_ms": int(time.time() * 1000),
        }
        try:
            await self._write_episodic_summary_to_oracle(oracle_entry)
            logger.info(
                "[UPSERT_EPISODIC_SUMMARY] STEP 4/4 PASSED - Oracle storage successful (secondary) - "
                "login_id=%s, message_id=%s",
                login_id, message_id,
            )
        except Exception as exc:
            logger.warning(
                "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY STEP 4/4 FAILED: ORACLE STORAGE FAILED (NON-CRITICAL) ===",
                extra={
                    "login_id": login_id,
                    "error": str(exc),
                    "exception_type": type(exc).__name__
                }
            )
            await self._queue_if_unreachable(
                "episodic_summary", oracle_entry, exc,
                f"conversation summary copy (conversation={conversation_id})",
            )

        logger.info(
            "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY COMPLETED ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "message_id": message_id
            }
        )
        return message_id
