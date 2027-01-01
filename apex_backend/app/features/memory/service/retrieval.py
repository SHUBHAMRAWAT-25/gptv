"""MemoryManager: reading memories, persona facts, raw turns and past summaries.

Moved out of manager.py unchanged. MemoryManager inherits this class.
"""

import asyncio
import logging
import json
import time
from typing import Any, Dict, List, Optional, Sequence
from app.features.memory.stores.qdrant_client import QdrantUnavailableError
from app.features.memory.stores.embeddings_client import (
    EmbeddingsServiceUnavailableError,
)
from app.features.memory.config import reliable_recall_enabled
from app.features.memory.recall import service as recall_service
from app.features.memory.service.constants import _STOPWORDS, _WORD_PATTERN

# Same logger as manager.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.service.manager")

EXCERPT_TIMEOUT_S = 2.0   # past chats: then the start of each summary is used instead


class RetrievalMixin:
    """Retrieval methods of MemoryManager."""

    
    async def retrieve_relevant_memories(
        self,
        login_id: str,
        query_text: str,
        exclude_conversation_id: Optional[str] = None,
        top_k: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve semantically relevant memories.
        
        Performs semantic search via Qdrant (if available), then fetches
        full content from Oracle. Falls back to Oracle-only retrieval
        if vector search is unavailable.
        
        Args:
            login_id: User login identifier
            query_text: Query text for semantic search
            exclude_conversation_id: Exclude current conversation
            top_k: Number of results (uses config default if None)
            
        Returns:
            List of memory dictionaries with content and metadata
        """
        if not self.config.semantic_search_enabled:
            logger.debug(
                "Semantic search disabled - skipping memory retrieval"
            )
            return []
        
        top_k = top_k or self.config.memory_top_k

        # Try semantic search first. Qdrant stores full content in the point
        # payload (see qdrant_client.search_similar), so results are usable
        # directly with no extra Oracle round-trip.
        if self.qdrant_client and self.embeddings_client:
            try:
                logger.info(
                    "=== SEMANTIC SEARCH: GENERATING QUERY EMBEDDING ===",
                    extra={
                        "login_id": login_id,
                        "query_text_length": len(query_text),
                        "query_preview": query_text[:80],
                    },
                )

                # Generate query embedding
                query_vector = await self.embeddings_client.generate_embedding(
                    query_text
                )

                logger.info(
                    "=== SEMANTIC SEARCH: QUERY EMBEDDING GENERATED ===",
                    extra={
                        "vector_length": len(query_vector),
                        "vector_sample": query_vector[:5] if query_vector else None,
                    },
                )

                # Search Qdrant, scoped to compact cross-conversation summaries
                # only - raw per-turn vectors are noisy and are excluded here
                # so a topic switch can never drag in unrelated raw chatter.
                logger.info(
                    "=== SEMANTIC SEARCH: QUERYING QDRANT ===",
                    extra={
                        "login_id": login_id,
                        "top_k": top_k,
                        "similarity_threshold": self.config.memory_similarity_threshold,
                        "memory_type": "episodic_summary",
                        "exclude_conversation_id": exclude_conversation_id,
                    },
                )

                qdrant_results = await self.qdrant_client.search_similar(
                    query_vector=query_vector,
                    login_id=login_id,
                    exclude_conversation_id=exclude_conversation_id,
                    top_k=top_k,
                    similarity_threshold=self.config.memory_similarity_threshold,
                    memory_type="episodic_summary",
                )

                logger.info(
                    "=== SEMANTIC SEARCH: QDRANT RESULTS ===",
                    extra={
                        "num_results": len(qdrant_results),
                        "results_preview": [
                            {
                                "similarity_score": r.get("similarity_score"),
                                "memory_type": r.get("memory_type"),
                                "content_length": len(r.get("content", "")),
                            }
                            for r in qdrant_results[:3]
                        ],
                    },
                )

                # A successful search that found nothing above the relevance
                # threshold means "no relevant memory exists" - return []
                # rather than falling through to the recency-only fallback
                # below. Only genuine search-infrastructure failure (caught
                # as exceptions) should trigger that fallback.
                #
                # Ranking (not admission - similarity_score above stays the
                # raw vector score used for the relevance gate) blends three
                # signals: the vector score, a recency-decay factor (stale
                # memories rank lower even if topically similar), and a
                # cheap lexical-overlap signal (hybrid retrieval, reranking
                # only - Qdrant's vector search already generated the
                # candidate set).
                for m in qdrant_results:
                    vector_score = m.get("similarity_score", 0.0)
                    decayed = self._apply_decay(vector_score, m.get("timestamp_ms"))
                    if self.config.memory_hybrid_retrieval_enabled:
                        lexical = self._lexical_score(query_text, m.get("content", ""))
                        alpha = self.config.memory_hybrid_vector_weight
                        m["hybrid_score"] = alpha * decayed + (1 - alpha) * lexical
                    else:
                        m["hybrid_score"] = decayed

                sorted_memories = sorted(
                    qdrant_results,
                    key=lambda m: m.get("hybrid_score", m.get("similarity_score", 0.0)),
                    reverse=True,
                )

                logger.info(
                    "Retrieved %d relevant memories via semantic search for login=%s",
                    len(sorted_memories),
                    login_id,
                )
                return sorted_memories
            except QdrantUnavailableError as exc:
                logger.warning(
                    "Qdrant unavailable for retrieval: %s", exc
                )
            except EmbeddingsServiceUnavailableError as exc:
                logger.warning(
                    "Embeddings service unavailable: %s", exc
                )
            except Exception as exc:
                logger.warning(
                    "Semantic search failed: %s", exc
                )

        # Fallback only reached when semantic search infrastructure itself is
        # unavailable (Qdrant/embeddings down) - not when it simply found no
        # relevant match. Recency-based and therefore not topic-aware, but
        # preferable to no memory at all during an outage.
        if self.config.fallback_to_oracle_only:
            return await self._retrieve_oracle_only(
                login_id=login_id,
                query_text=query_text,
                exclude_conversation_id=exclude_conversation_id,
                top_k=top_k,
            )

        return []
    
    async def _retrieve_oracle_only(
        self,
        login_id: str,
        query_text: str,
        exclude_conversation_id: Optional[str] = None,
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        """Fallback retrieval from Oracle when vector search unavailable.
        
        Returns recent memories for the user, excluding the current
        conversation.
        """
        try:
            memories = await self.oracle_dal.get_memories_by_login(
                login_id=login_id,
                exclude_conversation_id=exclude_conversation_id,
                limit=top_k * 2,  # Fetch more to allow filtering
            )
            
            # Filter out empty content (handle CLOB objects)
            valid_memories = []
            for m in memories:
                content = m.content
                # Handle CLOB objects - convert to string first
                if hasattr(content, 'read'):
                    content = content.read()
                if content and str(content).strip():
                    valid_memories.append(m.to_dict())
            
            # Sort by timestamp (most recent first)
            valid_memories.sort(
                key=lambda m: m.get("timestamp_ms", 0) or 0,
                reverse=True,
            )
            
            return valid_memories[:top_k]
        except Exception as exc:
            logger.warning(
                "Oracle-only retrieval failed: %s", exc
            )
            return []

    def _apply_decay(self, score: float, timestamp_ms: Optional[int]) -> float:
        """Exponential recency decay - stale memories rank lower even if
        topically similar (soft signal, does not affect the relevance gate).

        Disabled via config.memory_decay_enabled defaults to a no-op.
        """
        if not self.config.memory_decay_enabled or not timestamp_ms:
            return score
        age_days = max(0.0, (time.time() * 1000 - timestamp_ms) / 86400000.0)
        half_life = max(self.config.memory_decay_half_life_days, 0.01)
        decay = 0.5 ** (age_days / half_life)
        return score * decay

    def _lexical_score(self, query_text: str, content: str) -> float:
        """Cheap keyword-overlap reranking signal (hybrid retrieval).

        Stdlib-only (no lexical index/BM25 engine) - this only reorders the
        small candidate set Qdrant's vector search already returned, it is
        not an independent lexical retrieval path over the full corpus.
        """
        query_tokens = set(_WORD_PATTERN.findall((query_text or "").lower())) - _STOPWORDS
        content_tokens = set(_WORD_PATTERN.findall((content or "").lower())) - _STOPWORDS
        if not query_tokens or not content_tokens:
            return 0.0
        overlap = len(query_tokens & content_tokens)
        return overlap / len(query_tokens)

    async def get_persona_facts(
        self, login_id: str, temporary_chat: bool = False
    ) -> List[Dict[str, Any]]:
        """Read profile facts only from Oracle EM_USER_SUMMARY."""
        if temporary_chat:
            return []
 
        if not self.config.summary_enabled:
            logger.warning(
                "[PERSONA FACTS] User summary is disabled for login=%s",
                login_id,
            )
            return []
 
        if self.user_summary_service.hybrid_enabled:
            # Latest profile, Redis first (includes changes not yet in Oracle).
            facts = await self.user_summary_service.get_latest_persona_facts(login_id)
            return facts[:self.config.memory_persona_max_facts]

        facts = await self.oracle_dal.get_persona_facts_from_summary(login_id)
        return facts[:self.config.memory_persona_max_facts]

    # async def get_persona_facts(self, login_id: str, temporary_chat: bool = False) -> List[Dict[str, Any]]:
    #     """Fetch a user's durable persona facts (name, role, preferences, ...).

    #     Always fetched regardless of query topic - unlike episodic memories,
    #     these are not similarity-gated since a user's name/preferences are
    #     relevant to every conversation, not just topically similar ones.

    #     Tries multiple sources in order:
    #     1. Redis cache (fast, for session persistence)
    #     2. Oracle database (production persistence)
    #     3. Empty list (graceful degradation)

    #     Fails soft (returns []) so persona lookup issues never block chat.
    #     """
    #     # Skip persona facts retrieval if temporary chat mode is enabled
    #     if temporary_chat:
    #         logger.info(
    #             "[PERSONA FACTS] Skipped for login=%s (temporary chat mode)",
    #             login_id,
    #         )
    #         return []

    #     # The structured summary service checks the newest session cache
    #     # before Oracle, so a just-extracted fact cannot be hidden by an older
    #     # EM_USER_SUMMARY version.
    #     if self.config.summary_enabled:
    #         try:
    #             summary_facts = await self.user_summary_service.get_persona_facts(login_id)
    #             if summary_facts:
    #                 logger.info(
    #                     "[PERSONA FACTS] source=structured_user_summary login=%s count=%d",
    #                     login_id,
    #                     len(summary_facts),
    #                 )
    #                 return summary_facts[:self.config.memory_persona_max_facts]
    #         except Exception:
    #             logger.warning(
    #                 "[PERSONA FACTS] structured summary lookup failed for login=%s",
    #                 login_id,
    #                 exc_info=True,
    #             )

    #     # TIER 1: Try Redis cache first (fast lookup)
    #     try:
    #         redis_facts = await self._get_persona_facts_from_redis(login_id)
    #         if redis_facts:
    #             redis_facts = [
    #                 f for f in redis_facts
    #                 if str(f.get("key") or "").strip() and str(f.get("value") or "").strip()
    #             ]
    #             if redis_facts:
    #                 logger.info(
    #                     "[PERSONA FACTS] Retrieved %d facts from Redis for login=%s",
    #                     len(redis_facts),
    #                     login_id,
    #                 )
    #                 return redis_facts[:self.config.memory_persona_max_facts]
    #     except Exception as exc:
    #         logger.debug(
    #             "[PERSONA FACTS] Redis retrieval failed for login=%s: %s (continuing to Oracle)",
    #             login_id,
    #             exc,
    #         )

    #     # TIER 2: Try Oracle database (persistent, authoritative source)
    #     try:
    #         oracle_facts = await self.oracle_dal.get_persona_facts(
    #             login_id=login_id,
    #             limit=self.config.memory_persona_max_facts,
    #         )
    #         if oracle_facts:
    #             # Cache Oracle result in Redis for faster future retrieval (within same session)
    #             try:
    #                 await self._store_persona_facts_in_redis(login_id, oracle_facts)
    #             except Exception:
    #                 pass  # Non-critical
    #             logger.info(
    #                 "[PERSONA FACTS] Retrieved %d facts from Oracle for login=%s keys=%s",
    #                 len(oracle_facts),
    #                 login_id,
    #                 [f.get("key") for f in oracle_facts[:10]],
    #             )
    #             return oracle_facts
    #     except Exception as exc:
    #         logger.warning(
    #             "[PERSONA FACTS] Oracle retrieval failed for login=%s: %s",
    #             login_id,
    #             exc,
    #         )

    #     # TIER 3: No facts available - graceful degradation
    #     logger.info(
    #         "[PERSONA FACTS] No facts found for login=%s",
    #         login_id,
    #     )
    #     return []

    async def _get_persona_facts_from_redis(
        self, login_id: str
    ) -> Optional[List[Dict[str, Any]]]:
        """Retrieve persona facts from Redis cache (session-level, not persistent)."""
        try:
            from app.shared import redis_store

            key = f"persona_facts:{login_id}"
            cached = redis_store.r.get(key)
            if not cached:
                return None

            facts = json.loads(cached)
            logger.debug(
                "[REDIS] Retrieved %d persona facts for login=%s",
                len(facts) if isinstance(facts, list) else 0,
                login_id,
            )
            return facts if isinstance(facts, list) else None
        except Exception as exc:
            logger.debug(
                "[REDIS] Redis retrieval unavailable for login=%s: %s",
                login_id,
                exc,
            )
            return None

    async def _store_persona_facts_in_redis(
        self, login_id: str, facts: List[Dict[str, Any]], ttl_days: int = 1
    ) -> None:
        """Store persona facts in Redis for fast intra-session retrieval."""
        try:
            from app.shared import redis_store

            key = f"persona_facts:{login_id}"
            ttl_seconds = ttl_days * 24 * 60 * 60
            cached_json = json.dumps(facts)

            redis_store.r.setex(key, ttl_seconds, cached_json)
            logger.debug(
                "[REDIS] Cached %d persona facts for login=%s (TTL: %d days)",
                len(facts),
                login_id,
                ttl_days,
            )
        except Exception as exc:
            logger.debug(
                "[REDIS] Failed to cache persona facts for login=%s: %s",
                login_id,
                exc,
            )

    async def build_memory_context(
        self,
        login_id: str,
        query_text: str,
        exclude_conversation_id: Optional[str] = None,
        temporary_chat: bool = False,
        include_profile: bool = True,
    ) -> Optional[str]:
        """Build the memory context to inject for a chat turn.

        include_profile=False leaves out the user profile (persona facts),
        e.g. when the caller could not verify that login_id is the user.

        Contains the user profile (persona facts, not topic-gated) and, with
        the hybrid conversation-summary store, the summary of the current
        conversation (exclude_conversation_id). Summaries of EARLIER
        conversations are never included here: they reach the model only
        after the user agreed to an offer (past_context.py,
        find_past_summary_candidates / load_conversation_summaries).
        Returns None when there is nothing to add.
        """
        # Skip memory retrieval if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "[APEX chat] skipping memory retrieval (temporary chat mode) for login=%s",
                login_id,
            )
            return None

        persona_facts = (
            await self.get_persona_facts(login_id, temporary_chat=temporary_chat)
            if include_profile else []
        )
        if not include_profile:
            # Conversation summaries belong to login_id as well: without a
            # verified identity none are read (user isolation).
            return self._format_memory_context(persona_facts)
        current_summary = None
        if self.conversation_summary_hybrid_enabled and exclude_conversation_id:
            current_summary = await self._current_conversation_summary(
                login_id, exclude_conversation_id
            )
        return self._format_memory_context(persona_facts, current_summary=current_summary)

    def _format_memory_context(
        self,
        persona_facts: List[Dict[str, Any]],
        current_summary: Optional[str] = None,
    ) -> Optional[str]:
        """Format persona facts (+ the current conversation's summary) as one system message."""
        # Drop empty placeholder facts if any slipped through
        persona_facts = [
            f for f in (persona_facts or [])
            if str(f.get("key") or "").strip() and str(f.get("value") or "").strip()
        ]
        if not persona_facts and not current_summary:
            return None

        sections: List[str] = []

        if persona_facts:
            lines = [
                "Known durable facts about this user (APPLY these when relevant):",
                "When drafting emails, letters, leave applications, or messages, "
                "use these exact names/roles (e.g. address leave emails to "
                "manager_name). Prefer these over placeholders like "
                "'[Manager Name]' or 'Dear Sir/Madam' when a real value exists.",
            ]
            # Stable, readable ordering: identity first, then contacts, then rest
            priority = {
                "full_name": 0,
                "preferred_name": 1,
                "name": 2,
                "role": 3,
                "title": 4,
                "department": 5,
                "team": 6,
                "company": 7,
                "manager_name": 8,
                "manager_role": 9,
                "manager_email": 10,
            }
            ordered = sorted(
                persona_facts,
                key=lambda f: (
                    priority.get(str(f.get("key") or ""), 50),
                    str(f.get("key") or ""),
                ),
            )
            for fact in ordered:
                key = str(fact.get("key") or "").strip()
                value = str(fact.get("value") or "").strip()
                category = str(fact.get("category") or "").strip()
                if category:
                    lines.append(f"- {key}: {value} [{category}]")
                else:
                    lines.append(f"- {key}: {value}")
            sections.append("\n".join(lines))

        if current_summary:
            sections.append("Summary of this conversation so far:\n" + current_summary)

        return "\n\n".join(sections)

    async def search_raw_turns(
        self, login_id: str, query: str, conversation_id: Optional[str] = None
    ) -> str:
        """Search the user's own earlier messages by keyword; text for the model.

        The current conversation first, then older ones; Redis first, Oracle
        for what Redis does not hold (expired conversations, turns from
        before the Redis copy existed). Only login_id's turns are read: the
        caller has verified that login_id is the user.
        """
        from app.features.memory.stores import raw_turn_store as rts

        max_turns = max(1, int(getattr(self.config, "raw_turn_search_max_turns", 5)))
        max_chars = max(500, int(getattr(self.config, "raw_turn_search_max_chars", 3000)))
        keywords = rts.extract_keywords(query)
        if not keywords:
            return rts.format_results(query, [], keywords, conversation_id, max_chars)
        hits = await self._find_raw_turns(login_id, keywords, conversation_id, max_turns)
        return rts.format_results(query, hits, keywords, conversation_id, max_chars)

    async def count_past_raw_turn_hits(
        self, login_id: str, query: str, conversation_id: Optional[str] = None
    ) -> int:
        """How many of login_id's messages in OTHER conversations match query.

        Decides whether a past-conversation search is worth offering
        (past_context.py); no message text leaves this method.
        """
        from app.features.memory.stores import raw_turn_store as rts

        keywords = rts.extract_keywords(query)
        if not keywords:
            return 0
        max_turns = max(1, int(getattr(self.config, "raw_turn_search_max_turns", 5)))
        hits = await self._find_raw_turns(
            login_id, keywords, conversation_id, max_turns, include_current=False
        )
        return len(hits)

    async def _find_raw_turns(
        self,
        login_id: str,
        keywords: List[str],
        conversation_id: Optional[str],
        max_turns: int,
        include_current: bool = True,
    ) -> List[Dict[str, Any]]:
        """Matching turns: the current conversation first (unless left out), then older ones."""
        from app.features.memory.stores import raw_turn_store as rts

        store = self.raw_turn_store
        hits: List[Dict[str, Any]] = []
        seen = set()
        try:
            deleted = await self.deleted_conversation_ids(login_id)
        except Exception:
            deleted = set()

        def add(turns: List[Dict[str, Any]]) -> None:
            for turn in rts.rank([t for t in turns if t["conversation_id"] not in deleted], keywords):
                key = (turn["conversation_id"], turn["ts"])
                if key not in seen and len(hits) < max_turns:
                    seen.add(key)
                    hits.append(turn)

        sources = []
        # 1. The current conversation: Redis, else Oracle.
        if conversation_id and include_current:
            held = await store.get_turns(login_id, [conversation_id]) or {}
            current = held.get(conversation_id)
            if current is None:
                current = await self._oracle_turns(login_id, conversation_id)
                sources.append("oracle:current")
            else:
                sources.append("redis:current")
            add(current)
        # 2. Older conversations held in Redis.
        if len(hits) < max_turns:
            older = [c for c in await store.recent_conversations(login_id, 50)
                     if c != conversation_id]
            if older:
                held = await store.get_turns(login_id, older) or {}
                add([t for turns in held.values() for t in turns])
                sources.append(f"redis:{len(held)}")
        # 3. Oracle: everything else (it never expires).
        if len(hits) < max_turns:
            found = await self.oracle_dal.search_turns_by_keywords(login_id, keywords, limit=100)
            if found:
                if include_current:
                    add([t for t in found if t["conversation_id"] == conversation_id])
                add([t for t in found if t["conversation_id"] != conversation_id])
            sources.append(f"oracle:{len(found or [])}")
        logger.info(
            "[RAW_TURNS] search login=%s conversation=%s keywords=%s hits=%d sources=%s current=%s",
            login_id, conversation_id, keywords, len(hits), sources, include_current,
        )
        return hits

    async def _oracle_turns(self, login_id: str, conversation_id: str) -> List[Dict[str, Any]]:
        """One conversation's raw turns from Oracle, as raw_turn_store turns."""
        try:
            rows = await self.oracle_dal.get_memories_by_conversation(
                conversation_id=conversation_id, login_id=login_id, limit=1000,
            )
        except Exception:
            return []
        turns: Dict[int, Dict[str, Any]] = {}
        for row in rows:
            if row.role not in ("user", "assistant"):
                continue
            content = row.content.read() if hasattr(row.content, "read") else row.content
            turn = turns.setdefault(int(row.timestamp_ms or 0), {
                "conversation_id": conversation_id, "ts": int(row.timestamp_ms or 0),
                "user": "", "assistant": "",
            })
            if not turn[row.role]:
                turn[row.role] = str(content or "").strip()
        return list(turns.values())

    async def _current_conversation_summary(
        self, login_id: str, conversation_id: str
    ) -> Optional[str]:
        """The current conversation's summary (hybrid store), capped at 4000 chars.

        Read from the cached window first (one Redis read), then by id
        (Redis, then Oracle) when it is older than the window or missing.
        """
        store = self.conversation_summary_store
        window = await store.get_window(login_id)
        current = next(
            (s for s in window.summaries if s["conversation_id"] == conversation_id), None
        )
        if current is None:
            current = await store.get_summary(login_id, conversation_id)
        budget = max(0, int(getattr(self.config, "conversation_summary_context_max_chars", 12000)))
        text = (current or {}).get("summary") or ""
        logger.info(
            "[MEMORY CONTEXT] current conversation summary source=conversation_summary_hybrid/%s "
            "login=%s found=%s",
            window.source, login_id, bool(text),
        )
        return text[: min(4000, budget)] or None

    async def find_past_summary_candidates(
        self,
        login_id: str,
        query_text: str,
        current_conversation_id: Optional[str],
        exclude_ids: Sequence[str] = (),
    ) -> List[Dict[str, Any]]:
        """Summaries of earlier conversations that share words with the query.

        Only candidates for a consent offer (past_context.py): the caller has
        a model judge whether they would really help, and their text reaches
        the answering model only after the user agreed. Keyword prefilter, no
        model call: share of the query's words found in topic + summary at
        least past_context_min_keyword_score, best first, then most recent;
        at most past_context_max_candidates. Never the current conversation
        or exclude_ids (refused by the user). [] on any failure.
        """
        from app.features.memory.search import past_context

        excluded = set(exclude_ids or ()) | {current_conversation_id or ""}
        try:
            if self.conversation_summary_hybrid_enabled:
                window = await self.conversation_summary_store.get_window(login_id)
                records, source = list(window.summaries), f"hybrid/{window.source}"
            else:
                rows = await self.oracle_dal.list_conversation_summary_candidates(
                    login_id=login_id,
                    exclude_conversation_id=current_conversation_id,
                    limit=self.config.memory_recent_summary_limit,
                )
                records = [
                    {"conversation_id": r.get("conversation_id"), "summary": r.get("summary"),
                     "topic": r.get("topic"), "activity_ms": r.get("timestamp_ms") or 0}
                    for r in rows
                ]
                source = "EM_EPISODIC_SUMMARIES"
        except Exception:
            logger.warning("[PAST_CONTEXT] summary lookup failed for login=%s", login_id, exc_info=True)
            return []

        min_score = float(getattr(self.config, "past_context_min_keyword_score", 0.2))
        limit = max(1, int(getattr(self.config, "past_context_max_candidates", 5)))
        scored = []
        for record in records:
            if (
                not record.get("conversation_id")
                or record["conversation_id"] in excluded
                or not past_context.usable_summary(record)
            ):
                continue
            score = self._lexical_score(
                query_text, f"{record.get('topic') or ''} {record.get('summary') or ''}"
            )
            if score > 0 and score >= min_score:
                scored.append((score, int(record.get("activity_ms") or 0), record))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        candidates = [dict(record, keyword_score=score) for score, _ms, record in scored[:limit]]
        logger.info(
            "[PAST_CONTEXT] candidates source=%s login=%s summaries=%d candidates=%d",
            source, login_id, len(records), len(candidates),
        )
        return candidates

    async def find_past_chats_by_meaning(
        self,
        login_id: str,
        queries: Sequence[str],
        current_conversation_id: Optional[str],
        in_use: Sequence[str] = (),
    ) -> "tuple[List[Dict[str, Any]], bool]":
        """Earlier chats of login_id close in meaning to any of the queries.

        Used by conversation_consent.py. Returns (records, ok), best first, at
        most past_context_max_candidates. A record has conversation_id,
        summary, snippets (matching messages) and score (cosine similarity).
        Vectors of both the chat summaries and the single messages are
        searched, so a detail the summary left out is found too. A long summary
        also gets an excerpt: its part closest to the queries.

        in_use: chats this conversation already used. They are added (marked
        in_use) even when the search misses them, so a follow-up such as
        "what did I do there?" can still be answered from them.

        When Qdrant or the embeddings service is down, the latest summaries
        are returned with score None (similarity unknown): the model may still
        pick from them, but they are never enough to ask the user. ok is False
        when nothing could be looked up at all. Never the current or a deleted
        conversation. No message text is logged.
        """
        from app.features.memory.search import conversation_consent, past_chat_details, past_context

        limit = max(1, int(getattr(self.config, "past_context_max_candidates", 5)))
        min_score = float(getattr(self.config, "past_context_min_similarity", 0.45))
        reliable = reliable_recall_enabled()
        if reliable:
            limit = max(limit, recall_service.MAX_CHATS)
        max_snippets = recall_service.MAX_SNIPPETS if reliable else 3
        queries = [q for q in dict.fromkeys((q or "").strip() for q in queries) if q]
        if not queries:
            return [], True
        try:
            excluded = await self.deleted_conversation_ids(login_id)
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] deleted chats unknown, not searching: %s", type(exc).__name__)
            return [], False
        excluded = set(excluded) | {current_conversation_id or ""}

        hits = await self._past_chat_vector_hits(login_id, queries, current_conversation_id, min_score)
        if hits is None:
            try:
                window = await self._latest_conversation_summaries(login_id, current_conversation_id)
            except Exception as exc:
                logger.warning("[PAST_CONTEXT] summary fallback failed: %s", type(exc).__name__)
                return [], False
            records = [dict(r, score=None, snippets=[]) for r in window
                       if r.get("conversation_id") not in excluded and past_context.usable_summary(r)]
            return await self._with_chats_in_use(login_id, records, {}, in_use, excluded), True

        asked = {" ".join(q.lower().split()) for q in queries}
        chats: Dict[str, Dict[str, Any]] = {}
        failed = await asyncio.to_thread(self.failed_recalls.all, login_id) if reliable else set()
        for hit in recall_service.rank_hits(hits, failed):
            conversation_id = hit.get("conversation_id")
            content = str(hit.get("content") or "").strip()
            if not conversation_id or conversation_id in excluded or not content:
                continue
            is_summary = hit.get("memory_type") == "episodic_summary"
            if not is_summary and " ".join(content.lower().split()) in asked:
                continue  # the same question asked before holds no answer
            chat = chats.setdefault(conversation_id, {
                "conversation_id": conversation_id, "summary": "", "topic": "", "snippets": [],
                "score": float(hit.get("similarity_score") or 0.0),
                "activity_ms": hit.get("timestamp_ms") or 0,
            })
            if is_summary:
                if not chat["summary"] and past_context.usable_summary({"summary": content}):
                    chat["summary"] = content
            elif len(chat["snippets"]) < max_snippets and content not in chat["snippets"]:
                chat["snippets"].append(content)
        records = list(chats.values())[:limit]
        missing = [r["conversation_id"] for r in records if not r["summary"]]
        if missing:
            loaded = {s["conversation_id"]: s
                      for s in await self.load_conversation_summaries(login_id, missing)}
            for record in records:
                if record["conversation_id"] in loaded:
                    record["summary"] = loaded[record["conversation_id"]]["summary"]
        records = [r for r in records if r["summary"] or r["snippets"]]
        records = await self._with_chats_in_use(login_id, records, chats, in_use, excluded)
        try:
            await asyncio.wait_for(past_chat_details.add_excerpts(
                records, queries, conversation_consent.CHAT_CHARS, self._embed_or_none), EXCERPT_TIMEOUT_S)
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] no summary excerpts: %s", type(exc).__name__)
        logger.info("[PAST_CONTEXT] search by meaning: %d chat(s)", len(records))
        return records, True

    @property
    def failed_recalls(self) -> recall_service.FailedAttempts:
        """Noted recall attempts that found nothing (PAST_CONTEXT_RELIABLE_RECALL_ENABLED)."""
        from app.shared import redis_store

        return recall_service.FailedAttempts(
            lambda: redis_store.get_redis(), int(getattr(self.config, "past_context_choice_ttl_s", 2592000)))

    async def find_past_chats_by_keywords(
        self, login_id: str, message: str, current_conversation_id: Optional[str]
    ) -> List[Dict[str, Any]]:
        """Earlier chats whose stored messages share words with the message (Redis, then Oracle).

        For what the vector search does not hold, e.g. turns saved while it was down.
        """
        from app.features.memory.stores import raw_turn_store as rts

        # Raises when Redis is down: without the deleted ids nothing may be read.
        deleted = await self.deleted_conversation_ids(login_id)
        keywords = rts.extract_keywords(message)
        if not keywords:
            return []
        turns = await self._find_raw_turns(
            login_id, keywords, current_conversation_id, 2 * recall_service.MAX_CHATS, include_current=False)
        return recall_service.keyword_records([t for t in turns if t["conversation_id"] not in deleted])

    async def _with_chats_in_use(
        self, login_id: str, records: List[Dict[str, Any]], hits: Dict[str, Dict[str, Any]],
        in_use: Sequence[str], excluded: "set[str]",
    ) -> List[Dict[str, Any]]:
        """records plus the chats already in use, which are marked."""
        in_use = [i for i in dict.fromkeys(in_use) if i not in excluded]
        have = {r["conversation_id"] for r in records}
        missing = [i for i in in_use if i not in have]
        added = []
        for summary in await self.load_conversation_summaries(login_id, missing) if missing else []:
            hit = hits.get(summary["conversation_id"]) or {}
            added.append(dict(summary, score=hit.get("score"), snippets=hit.get("snippets") or []))
        return [dict(r, in_use=r["conversation_id"] in in_use) for r in [*records, *added]]

    async def _past_chat_vector_hits(
        self, login_id: str, queries: Sequence[str], current_conversation_id: Optional[str],
        min_score: float,
    ) -> Optional[List[Dict[str, Any]]]:
        """Qdrant hits for the queries; None when vector search is unavailable."""
        if not (self.config.semantic_search_enabled and self.qdrant_client and self.embeddings_client
                and self.qdrant_client.is_available):
            return None
        top = ((recall_service.SUMMARY_HITS, recall_service.TURN_HITS) if reliable_recall_enabled() else (8, 12))
        try:
            vectors = await asyncio.gather(
                *(self.embeddings_client.generate_embedding(q) for q in queries))
            found = await asyncio.gather(*(
                self.qdrant_client.search_similar(
                    query_vector=vector, login_id=login_id,
                    exclude_conversation_id=current_conversation_id,
                    top_k=top_k, similarity_threshold=min_score, memory_type=memory_type)
                for vector in vectors for memory_type, top_k in (("episodic_summary", top[0]), ("turn", top[1]))
            ))
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] search by meaning failed: %s", type(exc).__name__)
            return None
        if not self.qdrant_client.is_available:
            return None  # search_similar reports a failure this way, with no hits
        return [hit for hits in found for hit in hits]

    async def load_past_chat_details(
        self, login_id: str, records: Sequence[Dict[str, Any]], queries: Sequence[str]
    ) -> str:
        """The raw messages of the chosen earlier chats that fit the queries.

        records come from find_past_chats_by_meaning. Redis first; Oracle only
        for a chat Redis does not hold completely (raw_turns_for_chat). A short
        chat is given whole; of a long one, the messages closest in meaning to
        the queries, in their original order. "" when there is nothing.
        """
        from app.features.memory.search import past_chat_details as details

        deleted = await self.deleted_conversation_ids(login_id)
        records = [r for r in records if r.get("conversation_id") not in deleted]
        if not records:
            return ""
        held = await self.raw_turn_store.get_turns(
            login_id, [r["conversation_id"] for r in records]) or {}
        budget = max(1000, int(getattr(self.config, "past_context_detail_max_chars", 8000)))
        share = budget // len(records)
        blocks, said = [], []
        for number, record in enumerate(records, 1):
            turns = await self._raw_turns_for_chat(login_id, record, held.get(record["conversation_id"]))
            parts = await details.select(turns, queries, record.get("snippets") or [], share, self._embed_or_none)
            if parts:
                blocks.append(details.format_chat(number, parts))
                said += details.own_words(parts)
        logger.info("[PAST_CONTEXT] raw messages added for %d of %d chat(s)", len(blocks), len(records))
        return details.format_block(blocks, said)

    async def _raw_turns_for_chat(
        self, login_id: str, record: Dict[str, Any], held: Optional[List[Dict[str, Any]]]
    ) -> List[Dict[str, Any]]:
        """A chat's turns from Redis, or from Oracle when Redis misses some.

        Redis copies expire, so a chat continued later may be held only in
        part: that shows when a message the search found is not among them.
        """
        texts = {t[role].strip() for t in held or [] for role in ("user", "assistant")}
        if held and all(s.strip() in texts for s in record.get("snippets") or []):
            return held
        stored = await self._oracle_turns(login_id, record["conversation_id"])
        by_time = {t["ts"]: t for t in [*stored, *(held or [])]}
        return [by_time[ts] for ts in sorted(by_time)]

    async def _embed_or_none(self, texts: Sequence[str]) -> Optional[List[List[float]]]:
        if not self.embeddings_client:
            return None
        gate = asyncio.Semaphore(8)

        async def one(text: str) -> List[float]:
            async with gate:
                return await self.embeddings_client.generate_embedding(text)
        try:
            return list(await asyncio.gather(*(one(t) for t in texts)))
        except Exception as exc:
            logger.warning("[PAST_CONTEXT] embeddings unavailable: %s", type(exc).__name__)
            return None

    async def _latest_conversation_summaries(
        self, login_id: str, current_conversation_id: Optional[str]
    ) -> List[Dict[str, Any]]:
        """The user's latest conversation summaries (hybrid store, else Oracle)."""
        if self.conversation_summary_hybrid_enabled:
            return list((await self.conversation_summary_store.get_window(login_id)).summaries)
        rows = await self.oracle_dal.list_conversation_summary_candidates(
            login_id=login_id, exclude_conversation_id=current_conversation_id,
            limit=self.config.memory_recent_summary_limit)
        return [{"conversation_id": r.get("conversation_id"), "summary": r.get("summary"),
                 "topic": r.get("topic"), "activity_ms": r.get("timestamp_ms") or 0} for r in rows]

    async def load_conversation_summaries(
        self, login_id: str, conversation_ids: Sequence[str]
    ) -> List[Dict[str, Any]]:
        """Summaries of the given conversations of login_id, in the given order.

        Used once the user agreed to an offer. Hybrid store: Redis first,
        then Oracle (cached). Otherwise Oracle. Missing or unreadable ones
        are left out.
        """
        from app.features.memory.search import past_context

        loaded: List[Dict[str, Any]] = []
        for conversation_id in dict.fromkeys(conversation_ids or ()):
            try:
                if self.conversation_summary_hybrid_enabled:
                    record = await self.conversation_summary_store.get_summary(login_id, conversation_id)
                else:
                    record = await self._oracle_conversation_summary(login_id, conversation_id)
            except Exception:
                logger.warning(
                    "[PAST_CONTEXT] could not load summary login=%s conversation=%s",
                    login_id, conversation_id, exc_info=True,
                )
                record = None
            if record and past_context.usable_summary(record):
                loaded.append(record)
        logger.info(
            "[PAST_CONTEXT] loaded %d of %d agreed summaries for login=%s",
            len(loaded), len(conversation_ids or ()), login_id,
        )
        return loaded
