"""MemoryManager for episodic memory system.

Coordinates memory retrieval and ingestion across Qdrant,
Oracle, and embeddings service with graceful degradation.
"""

import asyncio
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

from app.features.memory.config import EpisodicMemoryConfig
from app.features.memory.stores.qdrant_client import QdrantClient, QdrantUnavailableError
from app.features.memory.stores.embeddings_client import (
    EmbeddingsClient,
    EmbeddingsServiceError,
    EmbeddingsServiceUnavailableError,
)
from app.features.memory.stores.dal import MemoryEntry, OracleDAL, OracleDALError
from app.features.memory.summaries.user_summary import UserSummaryService
from app.features.memory.service.retrieval import RetrievalMixin
from app.features.memory.service.ingest import IngestMixin
from app.features.memory.service.extraction import ExtractionMixin
from app.features.memory.service.conversation_summary import ConversationSummaryMixin
from app.features.memory.service.consolidation import ConsolidationMixin
from app.features.memory.service.oracle_recovery import OracleRecoveryMixin
from app.features.memory.service.deletion import DeletionMixin
from app.features.memory.service.constants import (  # noqa: F401  (re-exported; were defined here)
    _TRIVIAL_TURN_PATTERN,
    _EXTRACTION_SYSTEM_PROMPT,
    _CONVERSATION_SUMMARY_PROMPT,
    _CONVERSATION_SUMMARY_SHORTEN_PROMPT,
    _CONSOLIDATION_SYSTEM_PROMPT,
    _NAME_PATTERNS,
    _MANAGER_PATTERNS,
    _MANAGER_ROLE_PATTERN,
    _ROLE_COMPANY_PATTERNS,
    _LOCATION_PATTERN,
    _TEAM_PATTERN,
    _TEAMMATES_PATTERN,
    _DOB_PATTERN,
    _PROJECT_PATTERN,
    _STOPWORDS,
    _WORD_PATTERN,
)

logger = logging.getLogger(__name__)


class MemoryManager(
    RetrievalMixin,
    IngestMixin,
    ExtractionMixin,
    ConversationSummaryMixin,
    ConsolidationMixin,
    OracleRecoveryMixin,
    DeletionMixin,
):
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
        # Oracle outages: reconnect and retry failed writes (oracle_retry_queue.py).
        self._oracle_recovery_task: Optional[asyncio.Task] = None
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

        # Oracle outages: create the pool if it could not be created above,
        # and retry writes that failed while Oracle was unavailable.
        if getattr(self.oracle_dal, "configured", False):
            self._oracle_recovery_task = asyncio.create_task(
                self._oracle_recovery_worker()
            )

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

        # Stop the Oracle recovery worker (queued writes stay in Redis and
        # are retried after the next start).
        if self._oracle_recovery_task:
            self._oracle_recovery_task.cancel()
            try:
                await self._oracle_recovery_task
            except asyncio.CancelledError:
                pass
            self._oracle_recovery_task = None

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
            from app.shared import redis_store
            from app.features.memory.summaries.conversation_summary_store import (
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
            from app.shared import redis_store
            from app.features.memory.stores.raw_turn_store import RawTurnStore

            store = self._raw_turn_store = RawTurnStore(
                redis_factory=lambda: redis_store.get_redis(),
                ttl_s=int(getattr(self.config, "redis_conversation_ttl_s", 864000)),
                max_turns_per_conversation=int(
                    getattr(self.config, "raw_turn_redis_max_turns", 500)
                ),
            )
        return store

    # ------------------------------------------------------------------
    # Oracle outages (oracle_retry_queue.py): reconnect, retry failed writes
    # ------------------------------------------------------------------

    @property
    def oracle_retry_queue(self) -> Any:
        """Failed Oracle writes kept in Redis for retry, created on first use."""
        queue = getattr(self, "_oracle_retry_queue", None)
        if queue is None:
            from app.shared import redis_store
            from app.features.memory.stores.oracle_retry_queue import OracleRetryQueue

            queue = self._oracle_retry_queue = OracleRetryQueue(
                redis_factory=lambda: redis_store.get_redis(),
                retry_base_s=float(getattr(self.config, "oracle_retry_base_s", 30)),
                retry_max_s=float(getattr(self.config, "oracle_retry_max_s", 900)),
            )
        return queue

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
