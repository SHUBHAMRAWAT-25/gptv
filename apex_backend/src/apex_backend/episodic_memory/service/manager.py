"""MemoryManager for episodic memory system.

Coordinates memory retrieval and ingestion across Qdrant,
Oracle, and embeddings service with graceful degradation.
"""

import asyncio
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional
from uuid import uuid4

from apex_backend.episodic_memory.config import EpisodicMemoryConfig
from apex_backend.episodic_memory.qdrant_client import QdrantClient, QdrantUnavailableError
from apex_backend.episodic_memory.embeddings_client import (
    EmbeddingsClient,
    EmbeddingsServiceError,
    EmbeddingsServiceUnavailableError,
)
from apex_backend.episodic_memory.oracle_dal import MemoryEntry, OracleDAL, OracleDALError
from apex_backend.episodic_memory.user_summary import UserSummaryService

logger = logging.getLogger(__name__)

# Cheap pre-filter for greeting/acknowledgement-only turns - skips the
# extraction LLM call entirely for trivial chatter (reduces LLM/embedding
# overhead; these turns carry no durable facts or topic worth remembering).
_TRIVIAL_TURN_PATTERN = re.compile(
    r"^(hi|hello|hey|hiya|yo|thanks|thank you|thanks a lot|ty|ok|okay|k|"
    r"cool|nice|bye|goodbye|see ya|yes|no|yep|nope|sure|great|awesome|"
    r"got it|noted|perfect|good morning|good evening|good night|welcome)"
    r"[\s!.,]*$",
    re.IGNORECASE,
)

_EXTRACTION_SYSTEM_PROMPT = (
    "You are a JSON extractor. Output ONE JSON object only. "
    "No thinking, no markdown, no prose before or after the JSON.\n\n"
    "Input has 'User:' (human) and 'Assistant:' (AI). Extract ONLY from User text.\n"
    "Return exactly:\n"
    '{"profile_facts":[{"key":"...","value":"...","category":"..."}],'
    '"episodic_summary":"..."|null,"topic":"..."|null}\n\n'
    "profile_facts: atomic snake_case keys, one fact per object. Preferred keys: "
    "full_name, role, title, company, location, department, team, "
    "manager_name, manager_role, teammate_<firstname>, project_<slug>, date_of_birth.\n"
    "Categories (exact): personal_details, projects, tech_stack, interests, "
    "preferences, expertise_areas, work_style, work_contacts, other.\n"
    "If User says 'my manager/reporting manager is X' -> manager_name=X (work_contacts).\n"
    "If User says 'I work in/at COMPANY as ROLE' -> company + role.\n"
    "Skip greetings, OTPs, passwords, Aadhaar/PAN, assistant-invented names.\n"
    "If nothing durable, return "
    '{"profile_facts":[],"episodic_summary":null,"topic":null}.\n'
    "Example: "
    '{"profile_facts":[{"key":"full_name","value":"Sandip","category":"personal_details"},'
    '{"key":"manager_name","value":"Hemang Gor","category":"work_contacts"}],'
    '"episodic_summary":"User introduced themselves and named their manager",'
    '"topic":"introduction"}'
)

# The model writes only the text for the new messages; the code appends it
# to the stored summary, which is kept word for word. Asked to rewrite the
# whole summary, the local model dropped earlier topics (an introduction
# was lost once the conversation moved on to another subject).
_CONVERSATION_SUMMARY_PROMPT = (
    "You maintain the running summary of one conversation between a user and "
    "an assistant. You get the current summary (it may be empty) and the "
    "messages added since it was written. Write ONLY the text that continues "
    "the summary with these new messages. The current summary is kept as it "
    "is and your text is appended after it: do not repeat or rewrite it.\n"
    "Rules:\n"
    "- Keep every fact in the current summary by not touching it; use it only "
    "as context (names, what 'it' refers to).\n"
    "- Cover what is new: what the user asked, stated, decided or requested, "
    "and the key facts, figures, names, recommendations and conclusions in "
    "the assistant's answers. If a new message corrects an earlier fact, "
    "state the correction.\n"
    "- Use only information from the messages. Do not invent, generalize or "
    "add advice.\n"
    "- Plain prose in the third person ('The user ...'), in the order the "
    "topics came up. No headings, lists or markdown.\n"
    "- At most {limit} characters. Drop greetings and small talk, not facts.\n"
    "Return only the new text."
)

_CONVERSATION_SUMMARY_SHORTEN_PROMPT = (
    "Shorten this conversation summary to at most {limit} characters. Keep "
    "every fact, name, figure and decision; remove repetition and filler. "
    "Plain prose, no markdown. Return only the summary text."
)

_CONSOLIDATION_SYSTEM_PROMPT = (
    "Output ONE JSON object only. No thinking, no markdown, no prose.\n"
    "Transcript lines are labeled user/assistant. Extract ONLY from user lines.\n"
    "Return: "
    '{"profile_facts":[{"key":"...","value":"...","category":"..."}],'
    '"episodic_summary":"..."|null,"topic":"..."|null}\n'
    "Use atomic keys: full_name, role, company, location, manager_name, "
    "manager_role, teammate_<name>, project_<slug>. "
    "Categories: personal_details, projects, tech_stack, interests, "
    "preferences, expertise_areas, work_style, work_contacts, other. "
    "Always provide a non-empty episodic_summary describing the conversation, "
    "even for greetings or when there are no durable personal facts. "
    "If there are no durable facts, return an empty profile_facts list."
)

# Heuristic patterns for durable personal/work facts when the LLM returns
# prose/thinking instead of JSON (common with some chat models).
_NAME_PATTERNS = (
    re.compile(r"\bmy\s+name\s+is\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,3})", re.I),
    re.compile(r"\bi\s+am\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,2})(?=\s*[,.]|\s+and\s|\s+i\s|\s+work\b)", re.I),
)
_MANAGER_PATTERNS = (
    re.compile(
        r"\b(?:my\s+)?(?:reporting\s+)?manager\s+is\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,3})",
        re.I,
    ),
    re.compile(
        r"\bi\s+report\s+to\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,3})",
        re.I,
    ),
    re.compile(
        r"\b(?:my\s+)?boss\s+is\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,3})",
        re.I,
    ),
)
_MANAGER_ROLE_PATTERN = re.compile(
    r"\b(?:manager|boss)\s+is\s+[A-Za-z][A-Za-z.\-'\s]{1,40}?,\s*who\s+is\s+(?:a\s+|an\s+|the\s+)?"
    r"([A-Za-z][A-Za-z\s\-]+?)(?=\s*,|\s+we\b|\s+and\b|\.|$)",
    re.I,
)
_ROLE_COMPANY_PATTERNS = (
    re.compile(
        r"\bi\s+work\s+(?:in|at|for)\s+([A-Za-z0-9][A-Za-z0-9 &\-.]{1,40}?)\s+as\s+(?:a\s+|an\s+|the\s+)?"
        r"([A-Za-z][A-Za-z\s\-]{1,40}?)(?=\s*,|\s+located|\s+and\b|\.|$)",
        re.I,
    ),
)
_LOCATION_PATTERN = re.compile(
    r"\blocated\s+in\s+([A-Za-z0-9][A-Za-z0-9 ,.\-]{1,60}?)(?=\s+and\s+my|\s*,\s*my|\.|$)",
    re.I,
)
_TEAM_PATTERN = re.compile(
    r"\bwe\s+are\s+(?:the\s+)?([A-Za-z0-9][A-Za-z0-9 &\-]{1,40}?)\s*[Tt]eam\b",
    re.I,
)
_TEAMMATES_PATTERN = re.compile(
    r"\bworking\s+with\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,2})"
    r"(?:\s+and\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,2}))?",
    re.I,
)
_DOB_PATTERN = re.compile(
    r"\b(?:my\s+)?dob\s+is\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
    re.I,
)
_PROJECT_PATTERN = re.compile(
    r"\bon\s+([A-Za-z0-9][A-Za-z0-9 &\-]{1,40}?)\s+[Pp]rojects?\b",
    re.I,
)

# Small stdlib-only stopword list for the hybrid lexical/vector reranker -
# deliberately not a full NLP stopword corpus, just enough to keep the
# keyword-overlap signal from being dominated by function words. No new
# dependency (no nltk/spacy) - this only reranks the small candidate set
# Qdrant already returned, it is not a standalone lexical index.
_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "if", "then", "so", "of", "to",
    "in", "on", "at", "for", "with", "by", "is", "are", "was", "were",
    "be", "been", "being", "this", "that", "these", "those", "it", "its",
    "i", "you", "he", "she", "we", "they", "my", "your", "his", "her",
    "our", "their", "me", "him", "us", "them", "do", "does", "did",
    "have", "has", "had", "can", "could", "will", "would", "should",
    "may", "might", "not", "no", "yes", "as", "from", "about", "into",
    "up", "down", "out", "over", "under", "again", "further", "than",
    "too", "very", "just", "please", "help", "want", "need", "like",
})
_WORD_PATTERN = re.compile(r"[a-z0-9]+")


class MemoryManager:
    """Coordinates episodic memory operations.
    
    Manages the full lifecycle of memory operations:
    - Retrieval: semantic search + content fetch
    - Ingestion: embedding generation + dual storage
    - Health monitoring and graceful degradation
    """

    def __init__(self, config: Optional[EpisodicMemoryConfig] = None) -> None:
        """Initialize MemoryManager.
        
        Args:
            config: Memory configuration (loaded from env if None)
        """
        self.config = config or EpisodicMemoryConfig.from_env()
        
        # Initialize components
        self.qdrant_client = QdrantClient(
            url=self.config.qdrant_url,
            api_key=self.config.qdrant_api_key,
            collection=self.config.qdrant_collection,
            vector_size=self.config.qdrant_vector_size,
            distance=self.config.qdrant_distance,
            health_check_interval=self.config.qdrant_health_check_interval_s,
        ) if self.config.semantic_search_enabled else None
        
        self.embeddings_client = EmbeddingsClient(
            service_url=self.config.embeddings_service_url,
            model=self.config.embeddings_model,
            timeout=self.config.embeddings_timeout_s,
            max_retries=self.config.embeddings_max_retries,
            api_key=self.config.embeddings_api_key,
        ) if self.config.semantic_search_enabled else None
        
        self.oracle_dal = OracleDAL(
            dsn=self.config.oracle_dsn,
            user=self.config.oracle_user,
            password=self.config.oracle_password,
            pool_size=self.config.oracle_pool_size,
            min_connections=self.config.oracle_min_connections,
            max_connections=self.config.oracle_max_connections,
        )
        self.user_summary_service = UserSummaryService(
            config=self.config,
            oracle_dal=self.oracle_dal,
        )
        
        # State tracking
        self._started: bool = False
        self._shutting_down: bool = False
        self._ingest_queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._ingest_task: Optional[asyncio.Task] = None
        self._sweep_task: Optional[asyncio.Task] = None
        self._summary_persist_task: Optional[asyncio.Task] = None
        # CONVERSATION SUMMARY (hybrid): store and its background writer.
        self._conversation_summary_store: Any = None
        self._conv_summary_persist_task: Optional[asyncio.Task] = None
        # Fire-and-forget profile updates (kept referenced until done).
        self._background_tasks: set = set()

        # The event loop MemoryManager (and its httpx-based qdrant_client /
        # embeddings_client) were started on - see run_coroutine_threadsafe().
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    async def start(self) -> None:
        """Initialize all components."""
        if self._started:
            return

        logger.info("Starting MemoryManager...")

        # Captured so run_coroutine_threadsafe() can schedule work from
        # background threads onto this same loop - qdrant_client and
        # embeddings_client's httpx.AsyncClient instances get created below,
        # bound to whichever loop is running right now, and httpx clients
        # are not safe to reuse from a different event loop.
        self._loop = asyncio.get_running_loop()

        # Start Oracle DAL first (primary storage)
        await self.oracle_dal.start()
        
        # Start Qdrant client if enabled
        if self.qdrant_client:
            try:
                await self.qdrant_client.start()
                logger.info("Qdrant client started successfully")
            except Exception as exc:
                logger.warning(
                    "Qdrant client failed to start: %s. "
                    "Memory search will be unavailable.",
                    exc,
                )
        
        # Start embeddings client if enabled
        if self.embeddings_client:
            try:
                await self.embeddings_client.start()
                logger.info("Embeddings client started successfully")
            except Exception as exc:
                logger.warning(
                    "Embeddings client failed to start: %s. "
                    "Embedding generation will be unavailable.",
                    exc,
                )
        
        # Start ingest background worker
        self._ingest_task = asyncio.create_task(
            self._ingest_worker()
        )

        # Start consolidation/TTL sweep worker (idle-conversation
        # consolidation + optional stale-memory purge)
        self._sweep_task = asyncio.create_task(
            self._consolidation_sweep_worker()
        )

        # USER SUMMARY (hybrid): background Oracle writer, or a one-time
        # drain of profiles left pending while the flag was on.
        await self._start_summary_hybrid()
        await self._start_conversation_summary_hybrid()

        self._started = True
        logger.info("MemoryManager started")

    async def stop(self) -> None:
        """Shutdown all components gracefully."""
        if not self._started:
            return

        logger.info("Shutting down MemoryManager...")
        self._shutting_down = True

        # Stop ingest worker
        if self._ingest_task:
            self._ingest_task.cancel()
            try:
                await self._ingest_task
            except asyncio.CancelledError:
                pass

        # Stop sweep worker
        if self._sweep_task:
            self._sweep_task.cancel()
            try:
                await self._sweep_task
            except asyncio.CancelledError:
                pass

        # Let in-flight background profile updates finish (bounded), then
        # USER SUMMARY (hybrid): write pending profiles while Oracle is up.
        pending = [t for t in getattr(self, "_background_tasks", ()) if not t.done()]
        if pending:
            await asyncio.wait(
                pending,
                timeout=float(getattr(self.config, "summary_hybrid_flush_timeout_s", 20)),
            )
        await self._stop_summary_hybrid()
        await self._stop_conversation_summary_hybrid()

        # Stop components
        if self.qdrant_client:
            await self.qdrant_client.stop()
        if self.embeddings_client:
            await self.embeddings_client.stop()
        await self.oracle_dal.stop()

        self._loop = None
        self._started = False
        self._shutting_down = False
        logger.info("MemoryManager stopped")

    def run_coroutine_threadsafe(
        self, coro: Any, timeout: Optional[float] = None
    ) -> Any:
        """Run a MemoryManager coroutine from a non-event-loop thread.

        routes_chat.py's background chat-handling thread needs to call
        async MemoryManager methods synchronously. The previous approach
        (asyncio.run(coro) from that thread) creates a brand-new, throwaway
        event loop for every single call - but qdrant_client and
        embeddings_client's httpx.AsyncClient instances are bound to the
        loop MemoryManager.start() ran on (the main server loop) and are
        not safe to use from a different one. Under concurrent requests
        this intermittently surfaced as "Event loop is closed" once a
        throwaway loop from an earlier call had already been torn down.

        Scheduling onto the same loop the clients were created on via
        asyncio.run_coroutine_threadsafe (the standard primitive for this
        exact cross-thread scenario, safe under concurrent callers) fixes
        this at the source instead of making every client loop-aware.

        Falls back to asyncio.run(coro) if the main loop isn't available
        (e.g. called before start() or after stop() during a shutdown
        race) - degrades to the old behavior rather than raising, matching
        this module's graceful-degradation pattern elsewhere.
        """
        if self._loop is not None and self._loop.is_running():
            future = asyncio.run_coroutine_threadsafe(coro, self._loop)
            return future.result(timeout=timeout)
        return asyncio.run(coro)
    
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
            from apex_backend.infrastructure import redis_store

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
            from apex_backend.infrastructure import redis_store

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
        """Build the full memory context to inject for a chat turn.

        include_profile=False leaves out the user profile (persona facts),
        e.g. when the caller could not verify that login_id is the user.

        Combines two independently-sourced, independently-gated tiers:
          - persona facts: always included when present (not topic-gated),
            even if semantic search is disabled
          - episodic memories: included only when relevant to query_text
            (requires semantic search)
        Returns None when neither tier has anything to contribute, so the
        caller sends the current prompt only - never unrelated memory.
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
            return self._format_memory_context(persona_facts, [])
        if self.conversation_summary_hybrid_enabled:
            current_summary, episodic_memories = await self._select_conversation_summaries(
                login_id, query_text, exclude_conversation_id
            )
            return self._format_memory_context(
                persona_facts,
                episodic_memories,
                current_summary=current_summary,
                max_memories=None,
            )
        try:
            summaries = await self.oracle_dal.list_conversation_summary_candidates(
                login_id=login_id,
                exclude_conversation_id=exclude_conversation_id,
                limit=self.config.memory_recent_summary_limit,
            )
            logger.info("[MEMORY CONTEXT] source=EM_EPISODIC_SUMMARIES login=%s count=%d", login_id, len(summaries))
        except Exception:
            logger.warning("[MEMORY CONTEXT] EM_EPISODIC_SUMMARIES lookup failed for login=%s", login_id, exc_info=True)
            summaries = []
        episodic_memories = [
            {"role": "summary", "content": item["summary"][:4000]}
            for item in summaries
        ]
        return self._format_memory_context(persona_facts, episodic_memories)

    def _format_memory_context(
        self,
        persona_facts: List[Dict[str, Any]],
        episodic_memories: List[Dict[str, Any]],
        current_summary: Optional[str] = None,
        max_memories: Optional[int] = 3,
    ) -> Optional[str]:
        """Format persona facts + relevant episodic memories as one system message.

        current_summary is the summary of the ongoing conversation (hybrid
        conversation summaries); max_memories=None keeps every memory given.
        """
        # Drop empty placeholder facts if any slipped through
        persona_facts = [
            f for f in (persona_facts or [])
            if str(f.get("key") or "").strip() and str(f.get("value") or "").strip()
        ]
        if not persona_facts and not episodic_memories and not current_summary:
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

        if episodic_memories:
            lines = ["Relevant context from previous conversations:"]
            for i, memory in enumerate(episodic_memories[:max_memories], 1):
                role = memory.get("role", "unknown")
                content = memory.get("content", "")
                score = memory.get("similarity_score")
                prefix = f"Memory {i}"
                if score is not None:
                    prefix += f" (relevance: {score:.2f})"
                lines.append(f"{prefix} [{role}]: {content}")
            sections.append("\n".join(lines))

        return "\n\n".join(sections)

    async def ingest_turn(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        model_name: Optional[str] = None,
        background: bool = True,
        has_unanalyzed_attachments: bool = False,
        confidence: Optional[float] = None,
        temporary_chat: bool = False,
        update_profile: bool = True,
    ) -> Optional[str]:
        """Ingest a completed chat turn into episodic memory.

        update_profile=False skips the user-profile (summary) update, e.g.
        when the caller could not verify that login_id is the user.

        Stores the turn in Oracle synchronously and queues for
        async vector storage. Uses write-behind pattern for
        eventual consistency.

        Args:
            login_id: User login identifier
            conversation_id: Conversation identifier
            human_message: User's message text
            ai_message: Assistant's response text
            model_name: LLM model used for response
            background: Whether to run asynchronously
            has_unanalyzed_attachments: True when the caller detected files
                were attached to this turn but no content-analysis tool
                actually ran - i.e. the response may describe file content
                that was never really read. When True, the background
                worker skips summarization/persona extraction for this turn
                entirely (raw storage above still happens, for conversation
                replay - only cross-conversation memory derivation is
                skipped) so a possibly-fabricated file analysis is never
                immortalized as "remembered" fact.
            confidence: The agent's own confidence score for this turn, if
                available. Turns below config.memory_min_confidence_to_summarize
                are skipped the same way (0 disables this check).
            temporary_chat: If True, skip all memory storage (Qdrant, Oracle, Redis)

        Returns:
            Message ID if queued, None if disabled
        """
        logger.info(
            "=== EPISODIC MEMORY INGEST_TURN STARTED ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "semantic_search_enabled": self.config.semantic_search_enabled,
                "has_unanalyzed_attachments": has_unanalyzed_attachments,
                "confidence": confidence,
                "human_message_length": len(human_message),
                "ai_message_length": len(ai_message),
                "model_name": model_name,
                "temporary_chat": temporary_chat
            }
        )

        # Skip ingestion if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY INGEST_TURN SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return None

        # One timestamp for the Redis copy and the Oracle rows of this turn,
        # so the past-conversation search sees the same turn in both.
        turn_ts = int(time.time() * 1000)
        if getattr(self.config, "raw_turn_search_enabled", False):
            if not await self.raw_turn_store.append(
                login_id, conversation_id, turn_ts, human_message, ai_message
            ):
                logger.warning(
                    "[RAW_TURNS] Redis copy of a turn not stored (conversation=%s); "
                    "the search falls back to Oracle", conversation_id,
                )

        if not self.config.semantic_search_enabled:
            if self.config.summary_enabled and update_profile:
                # In the background: the model call must not hold up the
                # chat request that is waiting for ingest_turn to return.
                self._spawn_background(self._update_user_summary(
                    login_id=login_id,
                    human_message=human_message,
                    ai_message=ai_message,
                    has_unanalyzed_attachments=has_unanalyzed_attachments,
                    confidence=confidence,
                ))
            logger.warning(
                "=== EPISODIC MEMORY VECTOR INGEST SKIPPED (semantic search disabled) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return None

        # Store in Qdrant synchronously (primary storage)
        try:
            logger.info(
                "=== EPISODIC MEMORY STORING IN QDRANT (PRIMARY) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "human_message_length": len(human_message),
                    "ai_message_length": len(ai_message),
                    "model_name": model_name
                }
            )
            await self._store_in_qdrant(
                login_id=login_id,
                conversation_id=conversation_id,
                human_message=human_message,
                ai_message=ai_message,
                model_name=model_name,
                temporary_chat=temporary_chat,
            )
            logger.info(
                "=== EPISODIC MEMORY QDRANT STORAGE SUCCESSFUL ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
        except Exception as exc:
            logger.error(
                "=== EPISODIC MEMORY QDRANT STORAGE FAILED ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "error": str(exc),
                    "exception_type": type(exc).__name__
                },
                exc_info=True
            )

        # Store in Oracle asynchronously (secondary storage)
        try:
            logger.info(
                "=== EPISODIC MEMORY STORING IN ORACLE (SECONDARY) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "human_message_length": len(human_message),
                    "ai_message_length": len(ai_message),
                    "model_name": model_name
                }
            )
            await self._store_in_oracle(
                login_id=login_id,
                conversation_id=conversation_id,
                human_message=human_message,
                ai_message=ai_message,
                model_name=model_name,
                temporary_chat=temporary_chat,
                turn_ts=turn_ts,
            )
            logger.info(
                "=== EPISODIC MEMORY ORACLE STORAGE SUCCESSFUL ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
        except Exception as exc:
            logger.warning(
                "=== EPISODIC MEMORY ORACLE STORAGE FAILED (NON-CRITICAL) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "error": str(exc),
                    "exception_type": type(exc).__name__
                }
            )

        # Queue for async vector storage
        ingest_item = {
            "login_id": login_id,
            "conversation_id": conversation_id,
            "human_message": human_message,
            "ai_message": ai_message,
            "model_name": model_name,
            "has_unanalyzed_attachments": has_unanalyzed_attachments,
            "confidence": confidence,
            "temporary_chat": temporary_chat,
            "update_profile": update_profile,
        }

        try:
            logger.info(
                "=== EPISODIC MEMORY ADDING TO INGEST QUEUE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "queue_size_before": self._ingest_queue.qsize(),
                    "ingest_item_keys": list(ingest_item.keys())
                }
            )
            self._ingest_queue.put_nowait(ingest_item)
            logger.info(
                "=== EPISODIC MEMORY QUEUE ADDITION SUCCESSFUL ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "queue_size_after": self._ingest_queue.qsize()
                }
            )
            return ingest_item.get("message_id")
        except asyncio.QueueFull:
            logger.error(
                "=== EPISODIC MEMORY QUEUE FULL - DROPPING MEMORY ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "queue_size": self._ingest_queue.qsize(),
                    "current_queue_items": self._ingest_queue.qsize()
                }
            )
            return None
    
    async def _store_in_qdrant(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        model_name: Optional[str] = None,
        temporary_chat: bool = False,
    ) -> None:
        """Store turn content in Qdrant (primary storage).

        Generates embeddings and stores both human and AI messages
        in Qdrant with synchronous operations.
        """
        # Skip storage if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY QDRANT STORAGE SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return

        if not self.qdrant_client or not self.embeddings_client:
            logger.warning(
                "Qdrant or embeddings client not available - skipping Qdrant storage. "
                "login_id=%s, conversation_id=%s",
                login_id,
                conversation_id
            )
            return

        if not self.qdrant_client.is_available:
            logger.warning(
                "Qdrant unavailable - skipping Qdrant storage. "
                "login_id=%s, conversation_id=%s",
                login_id,
                conversation_id
            )
            return

        logger.debug(
            "_store_in_qdrant called - login_id=%s, conversation_id=%s, "
            "human_len=%d, ai_len=%d, model_name=%s",
            login_id,
            conversation_id,
            len(human_message),
            len(ai_message),
            model_name
        )

        human_id = str(uuid4())
        ai_id = str(uuid4())
        turn_ts = int(time.time() * 1000)

        logger.debug(
            "Created message IDs - human_id=%s, ai_id=%s",
            human_id,
            ai_id
        )

        # Generate embeddings for both messages
        try:
            human_vector = await self.embeddings_client.generate_embedding(human_message)
            ai_vector = await self.embeddings_client.generate_embedding(ai_message)

            logger.debug(
                "Generated embeddings - human_vector_len=%d, ai_vector_len=%d",
                len(human_vector),
                len(ai_vector)
            )

            # Store human message
            await self.qdrant_client.upsert_memory(
                message_id=human_id,
                conversation_id=conversation_id,
                login_id=login_id,
                role="user",
                content=human_message,
                vector=human_vector,
                timestamp_ms=turn_ts,
                memory_type="turn",
            )

            # Store AI message
            await self.qdrant_client.upsert_memory(
                message_id=ai_id,
                conversation_id=conversation_id,
                login_id=login_id,
                role="assistant",
                content=ai_message,
                vector=ai_vector,
                timestamp_ms=turn_ts,
                memory_type="turn",
            )

            logger.debug(
                "Successfully stored both messages in Qdrant - human_id=%s, ai_id=%s",
                human_id,
                ai_id
            )

        except Exception as exc:
            logger.error(
                "Failed to store messages in Qdrant: %s. "
                "login_id=%s, conversation_id=%s",
                exc,
                login_id,
                conversation_id,
                exc_info=True
            )
            raise

    async def _store_in_oracle(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        model_name: Optional[str] = None,
        temporary_chat: bool = False,
        turn_ts: Optional[int] = None,
    ) -> None:
        """Store turn content in Oracle (secondary storage).

        This is called asynchronously after Qdrant storage succeeds.
        Failures here are logged but don't affect the primary workflow.
        """
        # Skip storage if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY ORACLE STORAGE SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return

        if not self.oracle_dal._connected:
            logger.warning(
                "Oracle not connected - skipping _store_in_oracle. "
                "login_id=%s, conversation_id=%s",
                login_id,
                conversation_id
            )
            return

        logger.debug(
            "_store_in_oracle called - login_id=%s, conversation_id=%s, "
            "human_len=%d, ai_len=%d, model_name=%s",
            login_id,
            conversation_id,
            len(human_message),
            len(ai_message),
            model_name
        )

        human_id = str(uuid4())
        ai_id = str(uuid4())
        turn_ts = int(turn_ts or time.time() * 1000)

        logger.debug(
            "Created message IDs - human_id=%s, ai_id=%s",
            human_id,
            ai_id
        )

        # Use default embedding dimension (1024 based on logs showing vector_len=1024)
        default_embedding_dim = 1024

        human_memory = MemoryEntry(
            message_id=human_id,
            conversation_id=conversation_id,
            login_id=login_id,
            role="user",
            content=human_message,
            model_name=model_name,
            sequence_no=0,
            embedding_dim=default_embedding_dim,
            timestamp_ms=turn_ts,
        )

        ai_memory = MemoryEntry(
            message_id=ai_id,
            conversation_id=conversation_id,
            login_id=login_id,
            role="assistant",
            content=ai_message,
            model_name=model_name,
            sequence_no=1,
            embedding_dim=default_embedding_dim,
            timestamp_ms=turn_ts,
        )

        logger.debug(
            "Created MemoryEntry objects - human_memory=%s, ai_memory=%s",
            human_memory,
            ai_memory
        )

        logger.debug(
            "Calling store_batch_memories with %d memories",
            2
        )

        result = await self.oracle_dal.store_batch_memories([human_memory, ai_memory])

        logger.debug(
            "store_batch_memories returned: %d memories stored",
            result
        )

        # Record activity for the idle-consolidation sweep (best-effort -
        # touch_conversation never raises).
        await self.oracle_dal.touch_conversation(conversation_id, login_id, turn_ts)

    async def _ingest_worker(self) -> None:
        """Background worker for async vector ingestion.

        Processes queued ingest items, generates embeddings,
        and stores vectors in Qdrant.
        """
        logger.info("=== EPISODIC MEMORY INGEST WORKER STARTED ===")
        while not self._shutting_down:
            try:
                # Wait for item with timeout
                try:
                    item = await asyncio.wait_for(
                        self._ingest_queue.get(),
                        timeout=1.0,
                    )
                    logger.info(
                        "=== EPISODIC MEMORY INGEST WORKER GOT ITEM ===",
                        extra={
                            "login_id": item.get("login_id"),
                            "conversation_id": item.get("conversation_id"),
                            "queue_size": self._ingest_queue.qsize(),
                            "item_keys": list(item.keys())
                        }
                    )
                except asyncio.TimeoutError:
                    continue

                await self._process_ingest(item)
                self._ingest_queue.task_done()
                logger.info(
                    "=== EPISODIC MEMORY INGEST WORKER COMPLETED PROCESSING ===",
                    extra={
                        "queue_size": self._ingest_queue.qsize()
                    }
                )

            except asyncio.CancelledError:
                logger.info("=== EPISODIC MEMORY INGEST WORKER CANCELLED ===")
                break
            except Exception as exc:
                logger.error(
                    "=== EPISODIC MEMORY INGEST WORKER ERROR ===",
                    extra={
                        "error": str(exc),
                        "exception_type": type(exc).__name__
                    },
                    exc_info=True
                )
                await asyncio.sleep(5)

    # ------------------------------------------------------------------
    # USER SUMMARY hybrid storage lifecycle (summary_store.py)
    # ------------------------------------------------------------------

    def _spawn_background(self, coro: Any) -> "asyncio.Task":
        """Run coro as a task, keeping a reference until it finishes."""
        tasks = getattr(self, "_background_tasks", None)
        if tasks is None:
            tasks = self._background_tasks = set()
        task = asyncio.create_task(coro)
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return task

    async def _start_summary_hybrid(self) -> None:
        """Start the hybrid profile writer, or drain leftovers when it is off.

        Bounded by summary_hybrid_flush_timeout_s; never fails startup.
        """
        service = self.user_summary_service
        timeout = float(getattr(self.config, "summary_hybrid_flush_timeout_s", 20))
        if service.hybrid_enabled:
            try:
                removed = await asyncio.wait_for(
                    service.hybrid_store.purge_clean(), timeout=timeout
                )
                logger.info(
                    "[SUMMARY_HYBRID] Enabled; dropped %d clean cached profile(s)", removed
                )
            except Exception as exc:
                logger.warning(
                    "[SUMMARY_HYBRID] Could not drop clean cached profiles at startup: %s",
                    exc,
                )
            self._summary_persist_task = asyncio.create_task(
                self._summary_persist_worker()
            )
            return

        if not getattr(self.config, "summary_hybrid_drain_on_disable", False):
            return
        try:
            store = service.hybrid_store
            if not await asyncio.wait_for(store.pending_count(), timeout=timeout):
                return
            report = await asyncio.wait_for(store.drain(timeout), timeout=timeout + 5)
            logger.warning(
                "[SUMMARY_HYBRID] drain while disabled: %d persisted, %d left pending",
                report.count("persisted") + report.count("persisted_still_dirty"),
                report.remaining or 0,
            )
        except Exception as exc:
            logger.warning(
                "[SUMMARY_HYBRID] drain while disabled did not complete: %s", exc
            )

    async def _stop_summary_hybrid(self) -> None:
        """Stop the writer and write pending profiles (bounded)."""
        task = self._summary_persist_task
        self._summary_persist_task = None
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if not self.user_summary_service.hybrid_enabled:
            return
        timeout = float(getattr(self.config, "summary_hybrid_flush_timeout_s", 20))
        try:
            report = await asyncio.wait_for(
                self.user_summary_service.hybrid_store.flush(timeout), timeout=timeout + 5
            )
            log = logger.warning if report.remaining else logger.info
            log(
                "[SUMMARY_HYBRID] Shutdown flush: %d attempted, %s still pending",
                len(report.outcomes),
                report.remaining,
            )
        except Exception as exc:
            logger.warning("[SUMMARY_HYBRID] Shutdown flush did not complete: %s", exc)

    async def _summary_persist_worker(self) -> None:
        """Periodically write dirty profiles from Redis to Oracle.

        A separate loop from the consolidation sweep, which can spend
        minutes on model calls and would delay durability.
        """
        interval = max(1, int(getattr(self.config, "summary_hybrid_persist_interval_s", 10)))
        store = self.user_summary_service.hybrid_store
        logger.info("[SUMMARY_HYBRID] Profile writer started (every %ds)", interval)
        while not self._shutting_down:
            try:
                await asyncio.sleep(interval)
                if self._shutting_down:
                    break
                report = await store.persist_due()
                if report.outcomes:
                    logger.info(
                        "[SUMMARY_HYBRID] Writer pass: %s",
                        {o: report.count(o) for o in set(report.outcomes.values())},
                    )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("[SUMMARY_HYBRID] Writer pass failed: %s", exc)

    # ------------------------------------------------------------------
    # CONVERSATION SUMMARY (hybrid): see conversation_summary_store.py
    # ------------------------------------------------------------------

    @property
    def conversation_summary_hybrid_enabled(self) -> bool:
        """True when CONVERSATION_SUMMARY_HYBRID_ENABLED is on."""
        return bool(getattr(self.config, "conversation_summary_hybrid_enabled", False))

    @property
    def conversation_summary_store(self) -> Any:
        """The Redis + Oracle conversation-summary store, created on first use."""
        store = getattr(self, "_conversation_summary_store", None)
        if store is None:
            from apex_backend.infrastructure import redis_store
            from apex_backend.episodic_memory.conversation_summary_store import (
                HybridConversationSummaryStore,
            )

            store = self._conversation_summary_store = HybridConversationSummaryStore.from_config(
                self.config,
                oracle_dal=self.oracle_dal,
                redis_factory=lambda: redis_store.get_redis(),
            )
        return store

    # ------------------------------------------------------------------
    # PAST-CONVERSATION SEARCH: see raw_turn_store.py
    # ------------------------------------------------------------------

    @property
    def raw_turn_store(self) -> Any:
        """The Redis copy of the backend's raw turns, created on first use."""
        store = getattr(self, "_raw_turn_store", None)
        if store is None:
            from apex_backend.infrastructure import redis_store
            from apex_backend.episodic_memory.raw_turn_store import RawTurnStore

            store = self._raw_turn_store = RawTurnStore(
                redis_factory=lambda: redis_store.get_redis(),
                ttl_s=int(getattr(self.config, "redis_conversation_ttl_s", 864000)),
                max_turns_per_conversation=int(
                    getattr(self.config, "raw_turn_redis_max_turns", 500)
                ),
            )
        return store

    async def search_raw_turns(
        self, login_id: str, query: str, conversation_id: Optional[str] = None
    ) -> str:
        """Search the user's own earlier messages by keyword; text for the model.

        The current conversation first, then older ones; Redis first, Oracle
        for what Redis does not hold (expired conversations, turns from
        before the Redis copy existed). Only login_id's turns are read: the
        caller has verified that login_id is the user.
        """
        from apex_backend.episodic_memory import raw_turn_store as rts

        max_turns = max(1, int(getattr(self.config, "raw_turn_search_max_turns", 5)))
        max_chars = max(500, int(getattr(self.config, "raw_turn_search_max_chars", 3000)))
        keywords = rts.extract_keywords(query)
        if not keywords:
            return rts.format_results(query, [], keywords, conversation_id, max_chars)
        store = self.raw_turn_store
        hits: List[Dict[str, Any]] = []
        seen = set()

        def add(turns: List[Dict[str, Any]]) -> None:
            for turn in rts.rank(turns, keywords):
                key = (turn["conversation_id"], turn["ts"])
                if key not in seen and len(hits) < max_turns:
                    seen.add(key)
                    hits.append(turn)

        sources = []
        # 1. The current conversation: Redis, else Oracle.
        if conversation_id:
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
                current_first = [t for t in found if t["conversation_id"] == conversation_id]
                add(current_first)
                add([t for t in found if t["conversation_id"] != conversation_id])
            sources.append(f"oracle:{len(found or [])}")
        logger.info(
            "[RAW_TURNS] search login=%s conversation=%s keywords=%s hits=%d sources=%s",
            login_id, conversation_id, keywords, len(hits), sources,
        )
        return rts.format_results(query, hits, keywords, conversation_id, max_chars)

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

    async def _select_conversation_summaries(
        self,
        login_id: str,
        query_text: str,
        current_conversation_id: Optional[str],
    ) -> "tuple[Optional[str], List[Dict[str, Any]]]":
        """Current conversation summary and previous ones that fit the budget.

        All cached summaries (up to the window size) are candidates. The
        current conversation comes first; previous ones are ranked by keyword
        overlap with the query, then by recency. No model call. Each summary
        is capped at 4000 characters, as before; the total at
        conversation_summary_context_max_chars.
        """
        store = self.conversation_summary_store
        window = await store.get_window(login_id)
        candidates = list(window.summaries)
        current = None
        if current_conversation_id:
            current = next(
                (s for s in candidates if s["conversation_id"] == current_conversation_id),
                None,
            )
            if current is None:  # older than the window, or a cache miss
                current = await store.get_summary(login_id, current_conversation_id)
            candidates = [
                s for s in candidates if s["conversation_id"] != current_conversation_id
            ]

        budget = max(0, int(getattr(self.config, "conversation_summary_context_max_chars", 12000)))
        current_text = None
        if current:
            current_text = current["summary"][: min(4000, budget)] or None
            budget -= len(current_text or "")
        ranked = sorted(
            candidates,
            key=lambda s: (
                self._lexical_score(query_text, f"{s.get('topic') or ''} {s['summary']}"),
                s["activity_ms"],
            ),
            reverse=True,
        )
        selected: List[Dict[str, Any]] = []
        for summary in ranked:
            text = summary["summary"][:4000]
            if len(text) > budget:
                continue
            selected.append({"role": "summary", "content": text})
            budget -= len(text)
        logger.info(
            "[MEMORY CONTEXT] source=conversation_summary_hybrid/%s login=%s window=%d "
            "current=%s selected=%d",
            window.source, login_id, len(window.summaries), current is not None, len(selected),
        )
        return current_text, selected

    async def _save_conversation_summary(self, **fields: Any) -> bool:
        """Save a consolidated summary (upsert_conversation_summary fields).

        Hybrid on: Redis first, Oracle follows in the background. A Redis
        failure falls back to the direct Oracle write used when it is off.
        """
        if not self.conversation_summary_hybrid_enabled:
            return await self.oracle_dal.upsert_conversation_summary(**fields)

        from apex_backend.episodic_memory.conversation_summary_store import (
            COMMITTED,
            STALE,
            UNCHANGED,
            build_record,
        )

        login_id, conversation_id = fields["login_id"], fields["conversation_id"]
        store = self.conversation_summary_store
        record = build_record(
            login_id,
            conversation_id,
            fields["summary_content"],
            fields.get("topic"),
            fields["source_turn_count"],
            fields["consolidated_through_ts_ms"],
            fields["summary_timestamp_ms"],
            fields.get("model_name"),
        )
        try:
            result = await store.commit(login_id, conversation_id, record)
            if result.status in (COMMITTED, UNCHANGED, STALE):
                logger.info(
                    "[CONV_SUMMARY_HYBRID] %s conversation=%s login=%s rev=%s",
                    result.status, conversation_id, login_id, result.revision,
                )
                return True
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Redis write %s for conversation=%s; writing Oracle directly",
                result.status, conversation_id,
            )
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] Redis write failed for conversation=%s; "
                "writing Oracle directly: %s", conversation_id, exc,
            )
        saved = await self.oracle_dal.upsert_conversation_summary(**fields)
        if saved:
            try:
                await store.invalidate(login_id, conversation_id)
            except Exception:
                pass  # Redis down: reads use Oracle until it is back
        return saved

    async def _load_conversation_summary(
        self, login_id: str, conversation_id: str
    ) -> Optional[Dict[str, Any]]:
        """The stored summary to update (Redis first when the hybrid store is on).

        Raises when it cannot be read, so a read failure never restarts the
        summary from only the newest turns.
        """
        if self.conversation_summary_hybrid_enabled:
            return await self.conversation_summary_store.get_summary(
                login_id, conversation_id, strict=True
            )
        return await self.oracle_dal.get_conversation_summary_state(login_id, conversation_id)

    async def _merge_conversation_summary(
        self, conversation_id: str, previous: str, transcript_lines: List[str]
    ) -> Optional[str]:
        """Fold new transcript lines into the summary, one chunk per model call.

        Returns the updated summary (at most
        memory_conversation_summary_max_chars), or None when a model call
        gave no usable text; nothing is saved then.
        """
        limit = max(200, int(getattr(self.config, "memory_conversation_summary_max_chars", 2000)))
        chunk_chars = max(500, int(getattr(self.config, "memory_consolidation_chunk_chars", 5000)))
        chunks: List[str] = []
        current: List[str] = []
        size = 0
        for line in transcript_lines:
            line = line[:chunk_chars]
            if current and size + len(line) + 1 > chunk_chars:
                chunks.append("\n".join(current))
                current, size = [], 0
            current.append(line)
            size += len(line) + 1
        if current:
            chunks.append("\n".join(current))

        from apex_backend.libs.llm import chat as llm_chat

        summary = previous.strip()
        for number, chunk in enumerate(chunks, 1):
            # Room left under the cap for this chunk's text (some minimum,
            # or a long summary could not grow at all; shortened below), and
            # at most what one reply can hold.
            room = max(400, limit - len(summary) - 1) if summary else limit
            room = min(room, self._SUMMARY_ADDITION_MAX_CHARS)
            # The model sees only the latest part of a long summary: it is
            # context for the new text, which the code appends to the whole
            # summary. The full text would not fit the model's context window
            # (4096 tokens with the local model) next to a chunk of turns.
            context = self._summary_tail(summary, self._SUMMARY_CONTEXT_CHARS)
            messages = [
                {"role": "system", "content": _CONVERSATION_SUMMARY_PROMPT.format(limit=room)},
                {
                    "role": "user",
                    "content": f"Current summary:\n{context or '(none yet)'}\n\nNew messages:\n{chunk}",
                },
            ]
            try:
                raw = await asyncio.to_thread(
                    llm_chat, messages, 0.0, 1024, call_site="memory_consolidate"
                )
            except Exception as exc:
                logger.warning(
                    "Conversation consolidation LLM call failed for %s: %s", conversation_id, exc
                )
                return None
            addition = self._clean_summary_text(raw)
            shown = context.lstrip("\u2026 ")
            if summary and shown and addition.startswith(shown):
                # The model returned the summary it was shown after all.
                addition = addition[len(shown):].strip()
                if not addition:
                    logger.info(
                        "Consolidation chunk %d/%d conversation=%s added nothing new",
                        number, len(chunks), conversation_id,
                    )
                    continue
            if not addition:
                logger.warning(
                    "Consolidation chunk %d/%d conversation=%s: no usable model text",
                    number, len(chunks), conversation_id,
                )
                return None
            # The stored summary is kept word for word; only the cap below
            # can shorten it.
            text = f"{summary} {addition}".strip() if summary else addition
            if len(text) > limit:
                text = await self._shorten_summary(text, limit, llm_chat)
            logger.info(
                "Consolidation chunk %d/%d conversation=%s previous_length=%d summary_length=%d",
                number, len(chunks), conversation_id, len(summary), len(text),
            )
            if not text:
                return None
            summary = self._cap_summary_text(text, limit)
        return summary or None

    # Longest text the model is asked to add for one chunk of turns (one
    # reply of 1024 tokens), and how much of the stored summary it is shown.
    _SUMMARY_ADDITION_MAX_CHARS = 3000
    _SUMMARY_CONTEXT_CHARS = 3000
    # Shortening works on pieces of this size, each in its own model call,
    # so every request and reply fits a 4096-token context window.
    _SUMMARY_SHORTEN_PIECE_CHARS = 5000

    @staticmethod
    def _summary_tail(summary: str, max_chars: int) -> str:
        """The summary, or its last max_chars from a sentence start, marked '\u2026'."""
        if len(summary) <= max_chars:
            return summary
        tail = summary[-max_chars:]
        start = tail.find(". ")
        if 0 <= start < max_chars // 2:
            tail = tail[start + 2:]
        return "\u2026 " + tail.strip()

    @staticmethod
    def _split_summary(text: str, size: int) -> List[str]:
        """Split text into pieces of at most size characters, at sentence ends."""
        pieces: List[str] = []
        rest = text.strip()
        while len(rest) > size:
            cut = rest[:size]
            end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
            if end < size // 2:
                end = cut.rfind(" ")
            end = end + 1 if end > 0 else size
            pieces.append(rest[:end].strip())
            rest = rest[end:].strip()
        if rest:
            pieces.append(rest)
        return pieces

    async def _shorten_summary(self, text: str, limit: int, llm_chat: Any) -> str:
        """Shorten an over-limit summary, piece by piece, to about 3/4 of limit.

        Each piece keeps its place, so the oldest facts are condensed, not
        dropped. A piece whose model call fails is kept as it is; the caller
        caps what is still too long.
        """
        ratio = min(1.0, (limit * 0.75) / max(1, len(text)))
        shortened: List[str] = []
        for piece in self._split_summary(text, self._SUMMARY_SHORTEN_PIECE_CHARS):
            target = max(100, int(len(piece) * ratio))
            request = [
                {"role": "system", "content": _CONVERSATION_SUMMARY_SHORTEN_PROMPT.format(limit=target)},
                {"role": "user", "content": piece},
            ]
            try:
                shorter = self._clean_summary_text(await asyncio.to_thread(
                    llm_chat, request, 0.0, min(1800, target // 3 + 200),
                    call_site="memory_consolidate_retry",
                ))
            except Exception:
                shorter = ""
            shortened.append(shorter if shorter and len(shorter) < len(piece) else piece)
        return " ".join(shortened)

    def _clean_summary_text(self, raw: Optional[str]) -> str:
        """Model output as plain summary text; "" for errors, JSON or nothing."""
        text = self._strip_model_thinking(raw or "")
        if not text or text.startswith(("{", "[", "```")):
            return ""
        return re.sub(r"^(?:updated\s+)?summary\s*:\s*", "", text, flags=re.IGNORECASE).strip()

    @staticmethod
    def _cap_summary_text(text: str, limit: int) -> str:
        """Hard cap at limit characters, ending at a sentence when possible."""
        text = text.strip()
        if len(text) <= limit:
            return text
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("? "), cut.rfind("! "))
        if end >= limit // 2:
            return cut[: end + 1].strip()
        space = cut.rfind(" ")
        return (cut[:space] if space > 0 else cut).strip()

    async def _start_conversation_summary_hybrid(self) -> None:
        """Start the conversation-summary writer, or drain leftovers when off.

        Bounded by summary_hybrid_flush_timeout_s; never fails startup.
        """
        timeout = float(getattr(self.config, "summary_hybrid_flush_timeout_s", 20))
        if self.conversation_summary_hybrid_enabled:
            try:
                removed = await asyncio.wait_for(
                    self.conversation_summary_store.purge_clean(), timeout=timeout
                )
                logger.info(
                    "[CONV_SUMMARY_HYBRID] Enabled; dropped %d clean cached summaries", removed
                )
            except Exception as exc:
                logger.warning(
                    "[CONV_SUMMARY_HYBRID] Could not drop clean cached summaries at startup: %s",
                    exc,
                )
            self._conv_summary_persist_task = asyncio.create_task(
                self._conversation_summary_persist_worker()
            )
            return

        if not getattr(self.config, "summary_hybrid_drain_on_disable", False):
            return
        try:
            store = self.conversation_summary_store
            if not await asyncio.wait_for(store.pending_count(), timeout=timeout):
                return
            report = await asyncio.wait_for(store.drain(timeout), timeout=timeout + 5)
            logger.warning(
                "[CONV_SUMMARY_HYBRID] drain while disabled: %d persisted, %d left pending",
                report.count("persisted") + report.count("persisted_still_dirty"),
                report.remaining or 0,
            )
        except Exception as exc:
            logger.warning(
                "[CONV_SUMMARY_HYBRID] drain while disabled did not complete: %s", exc
            )

    async def _stop_conversation_summary_hybrid(self) -> None:
        """Stop the writer and write pending summaries (bounded)."""
        task = getattr(self, "_conv_summary_persist_task", None)
        self._conv_summary_persist_task = None
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if not self.conversation_summary_hybrid_enabled:
            return
        timeout = float(getattr(self.config, "summary_hybrid_flush_timeout_s", 20))
        try:
            report = await asyncio.wait_for(
                self.conversation_summary_store.flush(timeout), timeout=timeout + 5
            )
            log = logger.warning if report.remaining else logger.info
            log(
                "[CONV_SUMMARY_HYBRID] Shutdown flush: %d attempted, %s still pending",
                len(report.outcomes),
                report.remaining,
            )
        except Exception as exc:
            logger.warning("[CONV_SUMMARY_HYBRID] Shutdown flush did not complete: %s", exc)

    async def _conversation_summary_persist_worker(self) -> None:
        """Periodically write pending conversation summaries to Oracle."""
        interval = max(
            1, int(getattr(self.config, "conversation_summary_hybrid_persist_interval_s", 10))
        )
        store = self.conversation_summary_store
        logger.info("[CONV_SUMMARY_HYBRID] Summary writer started (every %ds)", interval)
        while not self._shutting_down:
            try:
                await asyncio.sleep(interval)
                if self._shutting_down:
                    break
                report = await store.persist_due()
                if report.outcomes:
                    logger.info(
                        "[CONV_SUMMARY_HYBRID] Writer pass: %s",
                        {o: report.count(o) for o in set(report.outcomes.values())},
                    )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("[CONV_SUMMARY_HYBRID] Writer pass failed: %s", exc)

    async def _consolidation_sweep_worker(self) -> None:
        """Periodic background sweep: idle-conversation consolidation +
        optional stale-memory TTL purge.

        Fully decoupled from the request path - same lifecycle as
        _ingest_worker (started in start(), cancelled in stop()). A single
        slow/failed sweep iteration never blocks chat traffic.
        """
        logger.info("Consolidation sweep worker started")
        last_ttl_sweep = 0.0
        while not self._shutting_down:
            try:
                await asyncio.sleep(
                    self.config.memory_consolidation_sweep_interval_s
                )
                if self._shutting_down:
                    break

                if self.config.memory_consolidation_enabled and self.embeddings_client:
                    await self._run_consolidation_sweep()

                # if self.config.summary_enabled:
                #     await self.user_summary_service.run_persistence_sweep()

                if (
                    self.config.memory_ttl_days > 0
                    and time.time() - last_ttl_sweep > 3600
                ):
                    await self._run_ttl_purge()
                    last_ttl_sweep = time.time()

            except asyncio.CancelledError:
                logger.info("Consolidation sweep worker cancelled")
                break
            except Exception as exc:
                logger.error(
                    "Error in consolidation sweep worker: %s", exc, exc_info=True
                )

    async def _run_consolidation_sweep(self) -> None:
        """Find idle, unconsolidated conversations and consolidate each."""
        now = time.time()
        idle_cutoff_ms = int((now - self.config.memory_conversation_idle_s) * 1000)
        # Conversations whose last attempt did not complete are retried with
        # backoff, so a short sweep interval does not repeat model calls.
        # A new turn (different last_turn_ts) makes them eligible at once.
        attempts = getattr(self, "_consolidation_attempts", None)
        if attempts is None:
            attempts = self._consolidation_attempts = {}
        # Forget entries long past due (keeps the escalation while relevant).
        for cid in [c for c, (_, due, _) in attempts.items() if due + 900 <= now]:
            del attempts[cid]
        backing_off = sum(1 for _, due, _ in attempts.values() if due > now)
        batch_size = self.config.memory_consolidation_sweep_batch_size
        try:
            candidates = await self.oracle_dal.get_idle_unconsolidated_conversations(
                idle_cutoff_ms=idle_cutoff_ms,
                limit=batch_size + backing_off,
            )
        except Exception as exc:
            logger.warning("Failed to fetch idle conversations: %s", exc)
            return

        retry_base = max(1, int(getattr(self.config, "memory_consolidation_retry_s", 60)))
        processed = 0
        for candidate in candidates:
            cid = candidate["conversation_id"]
            previous = attempts.get(cid)
            if previous and previous[0] == candidate["last_turn_ts"] and previous[1] > now:
                continue
            if processed >= batch_size:
                break
            processed += 1
            count = previous[2] + 1 if previous and previous[0] == candidate["last_turn_ts"] else 1
            # Recorded before the attempt; a successful consolidation leaves
            # the candidate list, so the entry is never consulted again.
            attempts[cid] = (
                candidate["last_turn_ts"],
                now + min(retry_base * 2 ** (count - 1), 900),
                count,
            )
            try:
                await self._consolidate_conversation(
                    conversation_id=candidate["conversation_id"],
                    login_id=candidate["login_id"],
                    last_turn_ts=candidate["last_turn_ts"],
                )
            except Exception as exc:
                logger.warning(
                    "Consolidation failed for conversation=%s: %s",
                    candidate.get("conversation_id"),
                    exc,
                )

    async def _consolidate_conversation(
        self, conversation_id: str, login_id: str, last_turn_ts: int
    ) -> None:
        """Update an idle conversation's summary with its new turns.

        Merges the stored summary with the raw turns added since it was
        written (capped at memory_conversation_summary_max_chars), and
        supersedes any per-turn episodic summaries for this conversation
        with the one consolidated result - keeps retrieval candidates clean
        (one entry per conversation instead of one per turn).
        """
        # The stored summary is updated, not regenerated: it is merged with
        # the turns added since it was written (consolidated_through_ts_ms).
        # Each model request holds the summary plus one chunk of new turns,
        # so it fits the model's context window. Sending the full transcript
        # did not: the model silently lost the start of the conversation.
        try:
            existing = await self._load_conversation_summary(login_id, conversation_id)
        except Exception as exc:
            logger.warning(
                "Could not read the stored summary of conversation=%s; leaving it "
                "eligible for retry: %s", conversation_id, exc,
            )
            return
        existing = existing or {}
        previous_text = str(existing.get("summary") or "").strip()
        since_ms = int(existing.get("consolidated_through_ts_ms") or 0) if previous_text else 0

        fetch_limit = 200
        try:
            turns = await self.oracle_dal.get_memories_by_conversation(
                conversation_id=conversation_id, login_id=login_id, limit=fetch_limit,
                after_timestamp_ms=since_ms or None,
            )
        except Exception as exc:
            logger.warning(
                "Failed to fetch Oracle turns for consolidation of %s: %s",
                conversation_id, exc,
            )
            return
        # Only user/assistant messages. Per-turn summaries (ROLE system) were
        # stored with MEMORY_TYPE NULL, which reads back as "turn".
        raw_turns = [
            t for t in turns
            if (t.memory_type or "turn") == "turn" and t.role in ("user", "assistant")
        ]
        if len(turns) >= fetch_limit and raw_turns:
            # More rows than fetched: the last turn may be incomplete, so it
            # is left for the next pass.
            last_ts = raw_turns[-1].timestamp_ms
            raw_turns = [t for t in raw_turns if t.timestamp_ms != last_ts] or raw_turns

        if not raw_turns:
            if previous_text and since_ms >= int(last_turn_ts or 0):
                await self.oracle_dal.mark_conversation_consolidated(conversation_id, last_turn_ts)
                logger.info(
                    "Conversation=%s has no turns after its stored summary; marked consolidated",
                    conversation_id,
                )
            else:
                logger.warning("No Oracle turns found for consolidation conversation=%s; leaving eligible for retry", conversation_id)
            return

        # New turns in order, whole turns only, at most
        # memory_consolidation_max_chars per pass; the rest follows next pass.
        max_chars = max(1, int(self.config.memory_consolidation_max_chars))
        transcript_lines: List[str] = []
        total_chars = 0
        through_ms = since_ms
        processed = 0
        index = 0
        while index < len(raw_turns):
            turn_ts = raw_turns[index].timestamp_ms
            group = []
            while index < len(raw_turns) and raw_turns[index].timestamp_ms == turn_ts:
                group.append(raw_turns[index])
                index += 1
            group_lines = []
            for turn in group:
                content = turn.content
                if hasattr(content, "read"):
                    content = content.read()
                content = str(content or "").strip()
                if content:
                    group_lines.append(f"{turn.role}: {content}")
            size = sum(len(line) + 1 for line in group_lines)
            if transcript_lines and total_chars + size > max_chars:
                break
            transcript_lines.extend(group_lines)
            total_chars += size
            processed += len(group)
            if turn_ts is not None:
                through_ms = int(turn_ts)

        if not transcript_lines:
            logger.warning("Empty transcript for consolidation conversation=%s; leaving eligible for retry", conversation_id)
            return

        summary = await self._merge_conversation_summary(
            conversation_id, previous_text, transcript_lines
        )
        if not summary:
            logger.warning("Empty conversation summary; leaving conversation=%s eligible for retry", conversation_id)
            return
        data = {"topic": existing.get("topic")}
        source_turn_count = processed + (
            int(existing.get("source_turn_count") or 0) if previous_text else 0
        )
        try:
            saved = await self._save_conversation_summary(
                login_id=login_id,
                conversation_id=conversation_id,
                summary_content=summary,
                topic=data.get("topic"),
                source_turn_count=source_turn_count,
                consolidated_through_ts_ms=through_ms,
                summary_timestamp_ms=int(time.time() * 1000),
                model_name="memory-consolidation",
            )
            if not saved:
                logger.warning("Conversation summary not saved; leaving conversation=%s eligible for retry", conversation_id)
                return
        except Exception:
            logger.exception("Failed to save conversation summary for conversation=%s", conversation_id)
            return
        if summary:
            # Delete old summaries - prioritize Qdrant (primary) then Oracle (secondary)
            if self.qdrant_client:
                try:
                    await self.qdrant_client.delete_by_conversation(
                        conversation_id=conversation_id,
                        login_id=login_id,
                        memory_type="episodic_summary",
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed to clear prior Qdrant summaries for %s: %s",
                        conversation_id, exc,
                    )

            # Oracle is secondary - try to delete but don't fail if it fails
            try:
                await self.oracle_dal.delete_episodic_summaries_by_conversation(
                    conversation_id, login_id
                )
            except Exception as exc:
                logger.warning(
                    "Failed to clear prior Oracle summaries for %s: %s",
                    conversation_id, exc,
                )

            await self._upsert_episodic_summary(login_id, conversation_id, summary)

        # Not marked when turns are left for the next pass (through_ms is
        # then older than the conversation's last turn).
        await self.oracle_dal.mark_conversation_consolidated(
            conversation_id, through_ms
        )
        if through_ms < int(last_turn_ts or 0):
            # Progress was saved: the next sweep continues without backoff.
            getattr(self, "_consolidation_attempts", {}).pop(conversation_id, None)

        # Retain raw turns so later summaries can include earlier conversation.
        # Deleting them here would make a subsequent update overwrite the full
        # summary using only the turns created since the previous sweep.
        if self.config.memory_delete_raw_turns_after_consolidation:
            logger.warning(
                "Retaining raw turns for conversation=%s so future summaries can be updated safely",
                conversation_id,
            )

        logger.info(
            "Consolidated conversation=%s login=%s", conversation_id, login_id
        )

    async def _run_ttl_purge(self) -> None:
        """Hard-delete memories past config.memory_ttl_days (disabled at 0)."""
        cutoff_ms = int(
            (time.time() - self.config.memory_ttl_days * 86400) * 1000
        )

        # Purge from Qdrant first (primary storage)
        if self.qdrant_client:
            try:
                await self.qdrant_client.delete_older_than(
                    older_than_ms=cutoff_ms, memory_type="episodic_summary",
                )
                logger.info("Qdrant TTL purge completed (primary storage)")
            except Exception as exc:
                logger.warning("Qdrant TTL purge failed: %s", exc)

        # Purge from Oracle (secondary storage)
        try:
            deleted = await self.oracle_dal.delete_older_than(
                older_than_ms=cutoff_ms, memory_type="episodic_summary",
            )
            logger.info("Oracle TTL purge removed %d rows (secondary storage)", deleted)
        except Exception as exc:
            logger.warning("Oracle TTL purge failed: %s", exc)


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
            from apex_backend.libs.llm import chat as llm_chat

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

        # Store in Oracle (SECONDARY STORAGE)
        try:
            await self.oracle_dal.store_batch_memories([
                MemoryEntry(
                    message_id=message_id,
                    conversation_id=conversation_id,
                    login_id=login_id,
                    role="system",
                    content=summary,
                    sequence_no=0,
                    embedding_dim=len(vector),
                    memory_type="episodic_summary",
                    model_name="episodic-summary-extractor",
                )
            ])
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

        logger.info(
            "=== EPISODIC MEMORY UPSERT_EPISODIC_SUMMARY COMPLETED ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "message_id": message_id
            }
        )
        return message_id

    async def _store_raw_turn_embeddings(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        temporary_chat: bool = False,
    ) -> None:
        """Embed and store raw human+assistant turns (pre-summarization behavior).

        Used whenever summarization is disabled or extraction fails, so
        ingestion never regresses versus the original behavior.
        """
        # Skip storage if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY RAW TURN STORAGE SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return

        message_id = str(uuid4())

        texts_to_embed = []
        if human_message.strip():
            texts_to_embed.append(("user", human_message))
        if ai_message.strip():
            texts_to_embed.append(("assistant", ai_message))

        if not texts_to_embed:
            return

        for role, text in texts_to_embed:
            try:
                vector = await self.embeddings_client.generate_embedding(text)

                if self.qdrant_client:
                    await self.qdrant_client.upsert_memory(
                        message_id=message_id,
                        conversation_id=conversation_id,
                        login_id=login_id,
                        role=role,
                        content=text,
                        vector=vector,
                        timestamp_ms=int(time.time() * 1000),
                        memory_type="turn",
                    )

                logger.info(
                    "Ingested raw %s turn for conversation %s - message_id=%s",
                    role, conversation_id, message_id,
                )
            except EmbeddingsServiceError as exc:
                logger.error(
                    "Failed to generate embedding for %s message: %s. "
                    "login_id=%s, conversation_id=%s",
                    role, exc, login_id, conversation_id,
                )
            except Exception as exc:
                logger.error(
                    "Error ingesting %s memory: %s. login_id=%s, conversation_id=%s",
                    role, exc, login_id, conversation_id, exc_info=True,
                )

    async def _update_user_summary(
        self,
        login_id: str,
        human_message: str,
        ai_message: str,
        has_unanalyzed_attachments: bool = False,
        confidence: Optional[float] = None,
    ) -> bool:
        """Extract, cache, and persist durable user facts for one turn."""
        if not self.config.summary_enabled:
            return False
        if self._is_trivial_turn(human_message):
            return False
        if (
            has_unanalyzed_attachments
            and self.config.memory_gate_unanalyzed_attachments
        ):
            return False
        if (
            self.config.memory_min_confidence_to_summarize > 0
            and confidence is not None
            and confidence < self.config.memory_min_confidence_to_summarize
        ):
            return False
        try:
            return await self.user_summary_service.update_from_turn(
                login_id=login_id,
                human_message=human_message,
                ai_message=ai_message,
            )
        except Exception as exc:
            logger.warning(
                "[SESSION_SUMMARY] Failed to update user summary for login=%s: %s",
                login_id,
                exc,
                exc_info=True,
            )
            return False

    async def _process_ingest(
        self,
        item: Dict[str, Any]
    ) -> None:
        """Process a single ingest item.

        Tries extraction (persona facts + one episodic summary) via a single
        background LLM call - this runs in the async ingest worker, fully
        decoupled from the user-facing chat response, so it adds no latency
        to the request path. Falls back to embedding the raw turn (original
        behavior) when summarization is disabled, the turn is trivial
        (greeting/ack), or extraction fails for any reason.
        """
        login_id = item["login_id"]
        conversation_id = item["conversation_id"]
        human_message = item["human_message"]
        ai_message = item["ai_message"]
        temporary_chat = item.get("temporary_chat", False)

        # Skip processing if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY INGEST PROCESS SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return

        logger.info(
            "=== EPISODIC MEMORY INGEST PROCESS START ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "human_message_length": len(human_message),
                "ai_message_length": len(ai_message),
                "has_unanalyzed_attachments": item.get("has_unanalyzed_attachments"),
                "confidence": item.get("confidence"),
                "semantic_search_enabled": self.config.semantic_search_enabled,
                "summarization_enabled": self.config.memory_summarization_enabled
            }
        )

        # CHECK 1: Trivial turn detection
        is_trivial = self._is_trivial_turn(human_message)
        logger.info(
            "=== EPISODIC MEMORY CHECK 1: TRIVIAL TURN DETECTION ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "is_trivial": is_trivial,
                "human_message_preview": (human_message or "")[:100]
            }
        )
        if is_trivial:
            logger.info(
                "=== EPISODIC MEMORY INGEST SKIPPED (trivial turn) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "human_message_preview": (human_message or "")[:100]
                }
            )
            return

        # CHECK 2: Unanalyzed attachments guard
        has_unanalyzed = item.get("has_unanalyzed_attachments")
        gate_enabled = self.config.memory_gate_unanalyzed_attachments
        logger.info(
            "=== EPISODIC MEMORY CHECK 2: UNANALYZED ATTACHMENTS GUARD ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "has_unanalyzed_attachments": has_unanalyzed,
                "gate_enabled": gate_enabled,
                "would_skip": bool(has_unanalyzed and gate_enabled)
            }
        )
        if has_unanalyzed and gate_enabled:
            logger.info(
                "=== EPISODIC MEMORY INGEST SKIPPED (unanalyzed attachments) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "human_message_preview": (human_message or "")[:100]
                }
            )
            return

        # CHECK 3: Confidence threshold
        min_confidence = self.config.memory_min_confidence_to_summarize
        turn_confidence = item.get("confidence")
        confidence_skip = (
            min_confidence > 0
            and turn_confidence is not None
            and turn_confidence < min_confidence
        )
        logger.info(
            "=== EPISODIC MEMORY CHECK 3: CONFIDENCE THRESHOLD ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "min_confidence": min_confidence,
                "turn_confidence": turn_confidence,
                "would_skip": confidence_skip
            }
        )
        if confidence_skip:
            logger.info(
                "=== EPISODIC MEMORY INGEST SKIPPED (low confidence) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "confidence": turn_confidence,
                    "threshold": min_confidence
                }
            )
            return

        # User-profile summaries are independent of episodic vector
        # summarization. They are updated after the response and before the
        # next request can retrieve memory.
        profile_updated = False
        if item.get("update_profile", True):
            profile_updated = await self._update_user_summary(
                login_id=login_id,
                human_message=human_message,
                ai_message=ai_message,
                has_unanalyzed_attachments=bool(has_unanalyzed),
                confidence=turn_confidence,
            )

        # CHECK 4: Summarization enabled + extraction
        extraction = None
        if self.config.memory_summarization_enabled:
            logger.info(
                "=== EPISODIC MEMORY CHECK 4: ATTEMPTING LLM EXTRACTION ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            extraction = await self._extract_memory(human_message, ai_message)
            if extraction:
                profile_facts = extraction.get("profile_facts", [])
                episodic_summary = extraction.get("episodic_summary")
                topic = extraction.get("topic")
                logger.info(
                    "=== EPISODIC MEMORY LLM EXTRACTION SUCCESSFUL ===",
                    extra={
                        "login_id": login_id,
                        "conversation_id": conversation_id,
                        "profile_facts_count": len(profile_facts),
                        "episodic_summary_preview": (episodic_summary or "")[:200] if episodic_summary else "NULL",
                        "topic": topic
                    }
                )
            else:
                logger.warning(
                    "=== EPISODIC MEMORY LLM EXTRACTION FAILED (returned None) ===",
                    extra={
                        "login_id": login_id,
                        "conversation_id": conversation_id
                    }
                )
        else:
            logger.info(
                "=== EPISODIC MEMORY SUMMARIZATION DISABLED - USING RAW TURN STORAGE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            # When summarization is disabled, skip extraction entirely
            await self._store_raw_turn_embeddings(
                login_id, conversation_id, human_message, ai_message, temporary_chat
            )
            return

        # FINAL DECISION: Store extraction or fall back to raw
        if extraction is not None:
            logger.info(
                "=== EPISODIC MEMORY STORING EXTRACTION ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            if (
                not profile_updated
                and self.config.summary_enabled
                and item.get("update_profile", True)
            ):
                try:
                    await self.user_summary_service.update_from_profile_facts(
                        login_id=login_id,
                        profile_facts=extraction.get("profile_facts") or [],
                    )
                except Exception:
                    logger.warning(
                        "[SESSION_SUMMARY] Extracted fact fallback failed for login=%s",
                        login_id, exc_info=True,
                    )
            await self._store_extraction(login_id, conversation_id, extraction)
            return

        logger.info(
            "=== EPISODIC MEMORY FALLING BACK TO RAW TURN STORAGE ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id
            }
        )
        await self._store_raw_turn_embeddings(
            login_id, conversation_id, human_message, ai_message, temporary_chat
        )

    async def health_check(self) -> Dict[str, Any]:
        """Get comprehensive health status."""
        result = {
            "service": "episodic_memory",
            "enabled": self.config.semantic_search_enabled,
            "started": self._started,
            "components": {},
        }
        
        if self.qdrant_client:
            result["components"]["qdrant"] = await self.qdrant_client.health_check()
        
        if self.embeddings_client:
            result["components"]["embeddings"] = await self.embeddings_client.health_check()
        
        result["components"]["oracle"] = await self.oracle_dal.health_check()
        
        # Overall status
        components = result["components"]
        oracle_healthy = components.get("oracle", {}).get("healthy", False)
        qdrant_available = components.get("qdrant", {}).get("available", False)
        embeddings_available = components.get("embeddings", {}).get(
            "available", True
        )
        
        if not self.config.semantic_search_enabled:
            result["status"] = "disabled"
        elif oracle_healthy:
            if qdrant_available and embeddings_available:
                result["status"] = "healthy"
            elif self.config.fallback_to_oracle_only:
                result["status"] = "degraded"
            else:
                result["status"] = "degraded"
        else:
            result["status"] = "unhealthy"
        
        return result
    
    def format_memories_as_system_message(
        self, memories: List[Dict[str, Any]]
    ) -> Optional[str]:
        """Format retrieved memories as a system message for LLM prompt.
        
        Args:
            memories: List of memory dictionaries from retrieve_relevant_memories
            
        Returns:
            Formatted system message string, or None if no memories
        """
        if not memories:
            return None
        
        # Limit to top 3 most relevant memories
        top_memories = memories[:3]
        
        lines = [
            "The following context from previous conversations may be relevant:",
            "",
        ]
        
        for i, memory in enumerate(top_memories, 1):
            role = memory.get("role", "unknown")
            content = memory.get("content", "")
            score = memory.get("similarity_score")
            
            if score is not None:
                lines.append(
                    f"Memory {i} (relevance: {score:.2f}):"
                )
            
            lines.append(f"[{role}]: {content}")
            lines.append("")
        
        return "\n".join(lines)
