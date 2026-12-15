"""Qdrant vector database client for episodic memory.

Provides vector storage and retrieval for semantic search.
Implements health checking and graceful degradation.
"""

import hashlib
import os
import time
import logging
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

import httpx

logger = logging.getLogger(__name__)


class QdrantConnectionError(Exception):
    """Raised when Qdrant connection fails."""

    pass


class QdrantUnavailableError(Exception):
    """Raised when Qdrant service is unavailable."""

    pass


class QdrantClient:
    """Async-compatible client for Qdrant vector database.
    
    Handles vector storage, retrieval, and collection management
    for episodic memory.
    """

    def __init__(
        self,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
        collection: Optional[str] = None,
        vector_size: Optional[int] = None,
        distance: Optional[str] = None,
        health_check_interval: Optional[int] = None,
    ) -> None:
        """Initialize Qdrant client.

        Args:
            url: Qdrant service URL (default: QDRANT_URL env var)
            api_key: Optional API key for authentication (default: QDRANT_API_KEY env var)
            collection: Collection name for episodic memory (default: QDRANT_COLLECTION env var)
            vector_size: Dimension of embedding vectors (default: QDRANT_VECTOR_SIZE env var)
            distance: Distance metric (default: QDRANT_DISTANCE env var)
            health_check_interval: Seconds between health checks (default: QDRANT_HEALTH_CHECK_INTERVAL_S env var)
        """
        self.url = (url or os.environ.get("QDRANT_URL", "http://devapexllm.nse.co.in:8080/qdrant")).rstrip("/")
        self.api_key = api_key or os.environ.get("QDRANT_API_KEY")
        self.collection = collection or os.environ.get("QDRANT_COLLECTION", "episodic_memory")
        self.vector_size = vector_size or int(os.environ.get("QDRANT_VECTOR_SIZE", "768"))
        self.distance = distance or os.environ.get("QDRANT_DISTANCE", "Cosine")
        self.health_check_interval = health_check_interval or int(os.environ.get("QDRANT_HEALTH_CHECK_INTERVAL_S", "30"))
        
        # Health check state
        self._available: bool = True
        self._last_health_check: float = 0.0
        self._health_check_in_progress: bool = False
        
        # HTTP client
        self._client: Optional[httpx.AsyncClient] = None
        self._connect_timeout = 5.0
        self._read_timeout = 10.0
    
    @property
    def is_available(self) -> bool:
        """Check if Qdrant is available based on last health check."""
        if not self._available:
            elapsed = time.time() - self._last_health_check
            if elapsed < self.health_check_interval:
                return False
            # Trigger re-check - return False since we can't await in sync property
            return False
        return True
    
    async def start(self) -> None:
        """Initialize the client and ensure collection exists."""
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=self._connect_timeout,
                read=self._read_timeout,
                write=self._read_timeout,
                pool=5.0,
            )
        )
        
        # Add API key header if configured
        if self.api_key:
            self._client.headers["api-key"] = self.api_key
        
        try:
            await self._ensure_collection()
            await self._perform_health_check()
            logger.info(
                "QdrantClient initialized: url=%s collection=%s",
                self.url,
                self.collection,
            )
        except Exception as exc:
            logger.warning(
                "QdrantClient initialization failed: %s. "
                "Memory search will degrade gracefully.",
                exc,
            )
            self._available = False
    
    async def stop(self) -> None:
        """Close the HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None
            logger.info("QdrantClient stopped")
    
    async def _ensure_collection(self) -> None:
        """Create the collection if it doesn't exist."""
        if not self._client:
            raise QdrantConnectionError("HTTP client not initialized")

        try:
            # Check if collection exists
            collections = await self._get_collections()
            existing = [c["name"] for c in collections.get("collections", [])]

            if self.collection not in existing:
                await self._create_collection()
                logger.info(
                    "Created Qdrant collection: %s", self.collection
                )
            else:
                logger.info(
                    "Qdrant collection already exists: %s", self.collection
                )

            await self._ensure_memory_type_index()
        except Exception as exc:
            logger.warning(
                "Failed to ensure collection: %s. Collection may already exist.", exc
            )
            self._available = False
            # Don't raise - allow graceful degradation
    
    async def _get_collections(self) -> Dict[str, Any]:
        """List existing collections."""
        response = await self._client.get(f"{self.url}/collections")
        response.raise_for_status()
        return response.json()
    
    async def _create_collection(self) -> None:
        """Create the episodic memory collection."""
        # Qdrant's REST API expects these exact-cased tags (Cosine/Dot/Euclid) -
        # anything else (e.g. all-caps "COSINE") is rejected with a 400
        # "did not match any variant of untagged enum VectorsConfig" error.
        distance_map = {
            "Cosine": "Cosine",
            "Dot": "Dot",
            "Euclidean": "Euclid",
        }
        qdrant_distance = distance_map.get(
            self.distance, "Cosine"
        )
        
        payload_schema = {
            "message_id": {
                "type": "keyword",
                "on_disk": True,
            },
            "conversation_id": {
                "type": "keyword",
                "on_disk": True,
            },
            "login_id": {
                "type": "keyword",
                "on_disk": True,
            },
            "role": {
                "type": "keyword",
                "on_disk": True,
            },
            "content": {
                "type": "text",
                "on_disk": True,
            },
            "content_hash": {
                "type": "keyword",
                "on_disk": True,
            },
            "timestamp_ms": {
                "type": "integer",
                "on_disk": True,
            },
        }

        payload = {
            "vectors": {
                "size": self.vector_size,
                "distance": qdrant_distance,
            },
            "optimizers_config": {
                "default_segment_number": 2,
                "memmap_threshold": 10000,
            },
            "hnsw_config": {
                "m": 16,
                "ef_construct": 100,
            },
            "wal_config": {
                "wal_capacity_mb": 32,
                "wal_segments_ahead": 0,
            },
            # Qdrant's scalar quantization is a tagged union - it must be
            # nested under a "scalar" key, not flattened with "type": "scalar".
            "quantization_config": {
                "scalar": {
                    "type": "int8",
                    "always_ram": True,
                },
            },
            "payload_schema": payload_schema,
        }
        
        response = await self._client.put(
            f"{self.url}/collections/{self.collection}",
            json=payload,
        )
        response.raise_for_status()

    async def _ensure_memory_type_index(self) -> None:
        """Create a payload index on memory_type for filter performance.

        Idempotent - Qdrant returns success even if an equivalent index
        already exists, and payload fields don't need pre-declared indexes
        to be filterable, this is purely a performance optimization for the
        memory_type filter used on every relevance-gated retrieval.
        """
        if not self._client:
            return
        try:
            response = await self._client.put(
                f"{self.url}/collections/{self.collection}/index",
                json={"field_name": "memory_type", "field_schema": "keyword"},
            )
            response.raise_for_status()
        except Exception as exc:
            logger.debug(
                "Could not ensure memory_type payload index (non-fatal): %s",
                exc,
            )

    async def _perform_health_check(self) -> bool:
        """Perform a health check on the Qdrant service."""
        if self._health_check_in_progress:
            return self._available
        
        if not self._client:
            return False
        
        self._health_check_in_progress = True
        try:
            response = await self._client.get(
                f"{self.url}/healthz",
                timeout=self._connect_timeout,
            )
            self._available = response.status_code == 200
            self._last_health_check = time.time()
            
            if self._available:
                logger.debug("Qdrant health check passed")
            else:
                logger.warning(
                    "Qdrant health check returned %d",
                    response.status_code,
                )
        except Exception as exc:
            logger.warning(
                "Qdrant health check failed: %s", exc
            )
            self._available = False
        finally:
            self._health_check_in_progress = False
        
        return self._available
    
    def _compute_content_hash(self, content: str) -> str:
        """Compute SHA256 hash for content deduplication."""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
    
    async def upsert_memory(
        self,
        message_id: str,
        conversation_id: str,
        login_id: str,
        role: str,
        content: str,
        vector: List[float],
        content_hash: Optional[str] = None,
        timestamp_ms: Optional[int] = None,
        memory_type: str = "turn",
    ) -> bool:
        """Store a memory vector in Qdrant.

        Args:
            message_id: Unique message identifier
            conversation_id: Conversation identifier
            login_id: User login identifier
            role: Message role (user/assistant/system)
            content: Message content
            vector: Embedding vector
            content_hash: SHA256 hash of content for deduplication
            timestamp_ms: Unix timestamp in milliseconds
            memory_type: "turn" (raw message, default) or "episodic_summary"
                (compact cross-conversation gist) - used to scope relevance-gated
                retrieval to summaries only

        Returns:
            True if successful, False otherwise
        """
        if not self.is_available:
            logger.warning(
                "Qdrant unavailable - skipping vector storage for %s",
                message_id,
            )
            return False
        
        if not self._client:
            raise QdrantConnectionError("HTTP client not initialized")
        
        if content_hash is None:
            content_hash = self._compute_content_hash(content)
        
        if timestamp_ms is None:
            timestamp_ms = int(time.time() * 1000)
        
        payload = {
            "message_id": message_id,
            "conversation_id": conversation_id,
            "login_id": login_id,
            "role": role,
            "content": content,
            "content_hash": content_hash,
            "timestamp_ms": timestamp_ms,
            "memory_type": memory_type,
        }
        
        point_id = str(uuid4())
        
        try:
            response = await self._client.put(
                f"{self.url}/collections/{self.collection}/points",
                json={
                    "points": [
                        {
                            "id": point_id,
                            "vector": vector,
                            "payload": payload,
                        }
                    ]
                },
            )
            response.raise_for_status()
            logger.debug(
                "Upserted memory %s to Qdrant", message_id
            )
            return True
        except Exception as exc:
            logger.error(
                "Failed to upsert memory %s to Qdrant: %s",
                message_id,
                exc,
            )
            self._available = False
            return False
    
    async def search_similar(
        self,
        query_vector: List[float],
        login_id: str,
        exclude_conversation_id: Optional[str] = None,
        top_k: int = 5,
        similarity_threshold: float = 0.7,
        memory_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Search for similar memories in Qdrant.

        Args:
            query_vector: Query embedding vector
            login_id: Filter by user login
            exclude_conversation_id: Exclude current conversation
            top_k: Number of results to return
            similarity_threshold: Minimum similarity score
            memory_type: If set, restrict results to this memory_type (e.g.
                "episodic_summary" so noisy raw-turn vectors never surface in
                relevance-gated retrieval)

        Returns:
            List of matching memory payloads with scores
        """
        logger.info(
            "=== QDRANT SEARCH_SIMILAR: START ===",
            extra={
                "login_id": login_id,
                "query_vector_length": len(query_vector) if query_vector else 0,
                "top_k": top_k,
                "similarity_threshold": similarity_threshold,
                "memory_type": memory_type,
                "exclude_conversation_id": exclude_conversation_id,
                "qdrant_url": self.url,
                "qdrant_collection": self.collection,
                "is_available": self.is_available,
            },
        )

        if not self.is_available:
            logger.warning(
                "=== QDRANT SEARCH_SIMILAR: QDRANT UNAVAILABLE ==="
            )
            return []

        if not self._client:
            raise QdrantConnectionError("HTTP client not initialized")

        # Build filter conditions
        filter_conditions: Dict[str, Any] = {
            "must": [
                {
                    "key": "login_id",
                    "match": {"value": login_id},
                }
            ]
        }

        if exclude_conversation_id:
            # Qdrant's actual "not equal to" match variant is "except" (a
            # list), not "exclude" - the wrong key here caused every real
            # chat-integrated search (routes_chat.py always passes this) to
            # 400 and silently fall back to unfiltered Oracle-only retrieval.
            filter_conditions["must"].append(
                {
                    "key": "conversation_id",
                    "match": {
                        "except": [exclude_conversation_id]
                    },
                }
            )

        if memory_type:
            filter_conditions["must"].append(
                {
                    "key": "memory_type",
                    "match": {"value": memory_type},
                }
            )

        search_filter = (
            filter_conditions if filter_conditions["must"] else None
        )

        logger.info(
            "=== QDRANT SEARCH_SIMILAR: FILTER BUILT ===",
            extra={
                "filter": search_filter,
            },
        )

        try:
            search_payload = {
                "vector": query_vector,
                "limit": top_k,
                "with_payload": True,
                "with_vector": False,
                "filter": search_filter,
                "score_threshold": similarity_threshold,
            }

            logger.info(
                "=== QDRANT SEARCH_SIMILAR: SENDING REQUEST ===",
                extra={
                    "url": f"{self.url}/collections/{self.collection}/points/search",
                    "score_threshold": similarity_threshold,
                    "limit": top_k,
                },
            )

            response = await self._client.post(
                f"{self.url}/collections/{self.collection}/points/search",
                json=search_payload,
            )
            response.raise_for_status()
            results = response.json()

            logger.info(
                "=== QDRANT SEARCH_SIMILAR: RESPONSE RECEIVED ===",
                extra={
                    "status_code": response.status_code,
                    "total_hits": len(results.get("result", [])),
                    "response_keys": list(results.keys()),
                },
            )

            # Filter and format results
            matching = []
            for hit in results.get("result", []):
                payload = hit.get("payload", {})
                score = hit.get("score", 0.0)

                logger.info(
                    "=== QDRANT SEARCH_SIMILAR: HIT EVALUATION ===",
                    extra={
                        "score": score,
                        "similarity_threshold": similarity_threshold,
                        "passes_threshold": score >= similarity_threshold,
                        "memory_type": payload.get("memory_type"),
                        "message_id": payload.get("message_id"),
                    },
                )

                if score >= similarity_threshold:
                    matching.append(
                        {
                            "message_id": payload.get("message_id"),
                            "conversation_id": payload.get(
                                "conversation_id"
                            ),
                            "login_id": payload.get("login_id"),
                            "role": payload.get("role"),
                            "content": payload.get("content"),
                            "content_hash": payload.get(
                                "content_hash"
                            ),
                            "timestamp_ms": payload.get(
                                "timestamp_ms"
                            ),
                            "memory_type": payload.get("memory_type"),
                            "similarity_score": score,
                        }
                    )
            
            logger.info(
                "=== QDRANT SEARCH_SIMILAR: COMPLETE ===",
                extra={
                    "login_id": login_id,
                    "matching_results": len(matching),
                    "results_preview": [
                        {
                            "message_id": r.get("message_id"),
                            "similarity_score": r.get("similarity_score"),
                            "memory_type": r.get("memory_type"),
                        }
                        for r in matching[:5]
                    ],
                },
            )
            return matching
        except Exception as exc:
            logger.error(
                "=== QDRANT SEARCH_SIMILAR: ERROR ===",
                extra={
                    "error": str(exc),
                    "exception_type": type(exc).__name__,
                    "login_id": login_id,
                },
                exc_info=True,
            )
            self._available = False
            return []
    
    async def delete_by_conversation(
        self,
        conversation_id: str,
        login_id: str,
        memory_type: Optional[str] = None,
    ) -> int:
        """Delete memories for a conversation.

        Args:
            conversation_id: Conversation to delete
            login_id: User login (for authorization)
            memory_type: If set, only delete points of this memory_type (e.g.
                deleting just the superseded per-turn 'episodic_summary'
                points during consolidation, leaving raw 'turn' points intact)

        Returns:
            Number of points deleted
        """
        if not self._client:
            raise QdrantConnectionError("HTTP client not initialized")

        must: List[Dict[str, Any]] = [
            {"key": "conversation_id", "match": {"value": conversation_id}},
            {"key": "login_id", "match": {"value": login_id}},
        ]
        if memory_type:
            must.append({"key": "memory_type", "match": {"value": memory_type}})

        try:
            response = await self._client.post(
                f"{self.url}/collections/{self.collection}/points/delete",
                json={"filter": {"must": must}},
            )
            response.raise_for_status()
            result = response.json()
            deleted = result.get("result", {}).get("deleted", 0)
            logger.info(
                "Deleted %d points for conversation %s",
                deleted,
                conversation_id,
            )
            return deleted
        except Exception as exc:
            logger.error(
                "Failed to delete Qdrant points: %s", exc
            )
            return 0

    async def find_near_duplicate(
        self,
        vector: List[float],
        login_id: str,
        similarity_threshold: float = 0.95,
        memory_type: str = "episodic_summary",
        exclude_conversation_id: Optional[str] = None,
    ) -> Optional[str]:
        """Check whether a near-identical memory already exists.

        Used before inserting a new episodic summary to avoid accumulating
        redundant near-duplicate points across conversations (semantic
        de-duplication, beyond the exact-match content_hash dedup already
        applied to raw turns). Returns the existing point's message_id if a
        match is found above the (high) dedup threshold, else None.
        """
        if not self.is_available or not self._client:
            return None

        must: List[Dict[str, Any]] = [
            {"key": "login_id", "match": {"value": login_id}},
            {"key": "memory_type", "match": {"value": memory_type}},
        ]
        if exclude_conversation_id:
            must.append(
                {
                    "key": "conversation_id",
                    "match": {"except": [exclude_conversation_id]},
                }
            )

        try:
            response = await self._client.post(
                f"{self.url}/collections/{self.collection}/points/search",
                json={
                    "vector": vector,
                    "limit": 1,
                    "with_payload": True,
                    "with_vector": False,
                    "filter": {"must": must},
                    "score_threshold": similarity_threshold,
                },
            )
            response.raise_for_status()
            results = response.json().get("result", [])
            if results and results[0].get("score", 0.0) >= similarity_threshold:
                return results[0].get("payload", {}).get("message_id")
            return None
        except Exception as exc:
            logger.warning("Semantic dedup check failed (non-fatal): %s", exc)
            return None

    async def delete_older_than(
        self,
        older_than_ms: int,
        memory_type: Optional[str] = None,
        login_id: Optional[str] = None,
    ) -> int:
        """Hard-delete points older than a cutoff (stale-memory TTL/GC)."""
        if not self._client:
            raise QdrantConnectionError("HTTP client not initialized")

        must: List[Dict[str, Any]] = [
            {"key": "timestamp_ms", "range": {"lt": older_than_ms}},
        ]
        if memory_type:
            must.append({"key": "memory_type", "match": {"value": memory_type}})
        if login_id:
            must.append({"key": "login_id", "match": {"value": login_id}})

        try:
            response = await self._client.post(
                f"{self.url}/collections/{self.collection}/points/delete",
                json={"filter": {"must": must}},
            )
            response.raise_for_status()
            deleted = response.json().get("result", {}).get("deleted", 0)
            logger.info("TTL purge deleted %d Qdrant points", deleted)
            return deleted
        except Exception as exc:
            logger.error("Qdrant TTL purge failed: %s", exc)
            return 0

    async def health_check(self) -> Dict[str, Any]:
        """Get detailed health status."""
        return {
            "service": "qdrant",
            "url": self.url,
            "collection": self.collection,
            "available": self.is_available,
            "last_health_check": self._last_health_check,
            "vector_size": self.vector_size,
            "distance": self.distance,
        }