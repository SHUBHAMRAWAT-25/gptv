"""Embeddings service client for episodic memory.

Generates vector embeddings via HTTP service with
retry logic and caching.
"""

import hashlib
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)


class EmbeddingsServiceError(Exception):
    """Raised when embeddings service fails."""

    pass


class EmbeddingsServiceUnavailableError(EmbeddingsServiceError):
    """Raised when embeddings service is unavailable."""

    pass


class EmbeddingsClient:
    """Client for external embeddings service.
    
    Generates 768-dimensional embedding vectors for text content.
    Implements retry logic, caching, and graceful degradation.
    """

    def __init__(
        self,
        service_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        max_retries: Optional[int] = None,
        api_key: Optional[str] = None,
    ) -> None:
        """Initialize embeddings client.

        Args:
            service_url: Embeddings service endpoint URL (default: EMBEDDINGS_SERVICE_URL env var)
            model: Model name to use for embeddings (default: EMBEDDINGS_MODEL env var)
            timeout: Request timeout in seconds (default: EMBEDDINGS_TIMEOUT_S env var)
            max_retries: Maximum retry attempts (default: EMBEDDINGS_MAX_RETRIES env var)
            api_key: API key for authentication (default: EMBEDDINGS_API_KEY env var)
        """
        # Use provided values or fall back to environment variables
        self.service_url = (service_url or os.environ.get("EMBEDDINGS_SERVICE_URL", "http://devapexllm.nse.co.in:8080/embeddings/v1/embeddings")).rstrip("/")
        self.model = model or os.environ.get("EMBEDDINGS_MODEL", "bge-m3")
        self.timeout = timeout or int(os.environ.get("EMBEDDINGS_TIMEOUT_S", "30"))
        self.max_retries = max_retries or int(os.environ.get("EMBEDDINGS_MAX_RETRIES", "3"))
        self.api_key = api_key or os.environ.get("EMBEDDINGS_API_KEY")

        # Embedding cache: content_hash -> (vector, timestamp)
        self._cache: Dict[str, Tuple[List[float], float]] = {}
        self._cache_max_size = 1000
        self._cache_ttl_s = 3600  # 1 hour

        # HTTP client
        self._client: Optional[httpx.AsyncClient] = None
        self._unavailable_until: float = 0.0
        self._consecutive_failures: int = 0
        self._failure_threshold: int = 5
    
    async def start(self) -> None:
        """Initialize the HTTP client."""
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=5.0,
                read=self.timeout,
                write=self.timeout,
                pool=10.0,
            ),
            follow_redirects=True,
            headers=headers,
        )
        logger.info(
            "EmbeddingsClient initialized: url=%s model=%s api_key=%s",
            self.service_url,
            self.model,
            "set" if self.api_key else "not set",
        )
    
    async def stop(self) -> None:
        """Close the HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None
            logger.info("EmbeddingsClient stopped")
    
    def _compute_content_hash(self, content: str) -> str:
        """Compute hash for caching."""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
    
    def _get_cached_embedding(self, content: str) -> Optional[List[float]]:
        """Get embedding from cache if available and not expired."""
        content_hash = self._compute_content_hash(content)
        cached = self._cache.get(content_hash)
        
        if cached is None:
            return None
        
        vector, timestamp = cached
        if time.time() - timestamp > self._cache_ttl_s:
            # Expired
            del self._cache[content_hash]
            return None
        
        return vector
    
    def _cache_embedding(
        self, content: str, vector: List[float]
    ) -> None:
        """Cache an embedding."""
        if len(self._cache) >= self._cache_max_size:
            # Evict oldest entry
            oldest_key = None
            oldest_time = float("inf")
            for k, (_, t) in self._cache.items():
                if t < oldest_time:
                    oldest_key = k
                    oldest_time = t
            if oldest_key:
                del self._cache[oldest_key]
        
        content_hash = self._compute_content_hash(content)
        self._cache[content_hash] = (vector, time.time())
    
    def _is_circuit_open(self) -> bool:
        """Check if circuit breaker is open."""
        if self._consecutive_failures < self._failure_threshold:
            return False
        
        if time.time() < self._unavailable_until:
            return True
        
        # Timeout elapsed, try again
        self._consecutive_failures = 0
        return False
    
    @retry(
        retry=retry_if_exception_type(
            (EmbeddingsServiceUnavailableError, httpx.TimeoutException)
        ),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        reraise=True,
    )
    async def generate_embedding(
        self, text: str
    ) -> List[float]:
        """Generate embedding for a single text.
        
        Args:
            text: Input text to embed
            
        Returns:
            List of float values representing the embedding vector
            
        Raises:
            EmbeddingsServiceUnavailableError: If service is unavailable
            EmbeddingsServiceError: If generation fails
        """
        if self._is_circuit_open():
            raise EmbeddingsServiceUnavailableError(
                "Embeddings service circuit breaker open"
            )
        
        # Check cache first
        cached = self._get_cached_embedding(text)
        if cached is not None:
            logger.debug("Cache hit for embedding")
            return cached
        
        if not self._client:
            raise EmbeddingsServiceUnavailableError(
                "HTTP client not initialized"
            )
        
        payload = {
            "input": text,
            "model": self.model,
        }
        
        try:
            response = await self._client.post(
                self.service_url,
                json=payload,
            )
            
            if response.status_code == 429:
                self._consecutive_failures += 1
                self._unavailable_until = time.time() + 60
                raise EmbeddingsServiceUnavailableError(
                    "Rate limited by embeddings service"
                )
            
            response.raise_for_status()
            result = response.json()
            
            # Parse response - handle both OpenAI-style and custom formats
            vector = self._extract_vector(result)
            
            if vector is None:
                raise EmbeddingsServiceError(
                    f"Invalid response format: {result}"
                )
            
            # Cache the result
            self._cache_embedding(text, vector)
            
            # Reset failure counter on success
            self._consecutive_failures = 0
            
            logger.debug(
                "Generated embedding: text_len=%d vector_dim=%d",
                len(text),
                len(vector),
            )
            return vector
            
        except httpx.TimeoutException:
            self._consecutive_failures += 1
            raise
        except httpx.HTTPStatusError as exc:
            self._consecutive_failures += 1
            raise EmbeddingsServiceError(
                f"HTTP {exc.response.status_code}: {exc.response.text}"
            ) from exc
        except Exception as exc:
            self._consecutive_failures += 1
            raise EmbeddingsServiceError(
                f"Embedding generation failed: {exc}"
            ) from exc
    
    async def generate_batch_embeddings(
        self, texts: List[str]
    ) -> List[Optional[List[float]]]:
        """Generate embeddings for a batch of texts.
        
        Args:
            texts: List of input texts
            
        Returns:
            List of embedding vectors (None for failed texts)
        """
        results: List[Optional[List[float]]] = []
        
        for text in texts:
            try:
                vector = await self.generate_embedding(text)
                results.append(vector)
            except Exception as exc:
                logger.warning(
                    "Failed to generate embedding: %s", exc
                )
                results.append(None)
        
        return results
    
    def _extract_vector(
        self, response: Dict[str, Any]
    ) -> Optional[List[float]]:
        """Extract embedding vector from service response.
        
        Handles multiple response formats:
        - OpenAI-style: {data: [{embedding: [...]}]}
        - Custom: {embedding: [...], vector: [...]}
        - Ollama /api/embed: {embeddings: [[...]]}
        - Simple: [[...]]
        """
        if not isinstance(response, dict):
            return None
        
        # OpenAI-style response
        if "data" in response and isinstance(response["data"], list):
            if response["data"] and len(response["data"]) > 0:
                first = response["data"][0]
                if isinstance(first, dict):
                    return first.get("embedding")
        
        # Direct embedding field
        if "embedding" in response:
            return response["embedding"]
        
        # Vector field
        if "vector" in response:
            return response["vector"]
        
        # Ollama /api/embed: {"embeddings": [[...]]} (one vector per input)
        embeddings = response.get("embeddings")
        if (
            isinstance(embeddings, list)
            and embeddings
            and isinstance(embeddings[0], list)
            and embeddings[0]
            and all(isinstance(x, (int, float)) for x in embeddings[0])
        ):
            return embeddings[0]

        # Try to find any list of floats
        for key in ("embedding", "vector", "embeddings"):
            if key in response and isinstance(response[key], list):
                if response[key] and isinstance(response[key][0], float):
                    return response[key]
        
        return None
    
    async def health_check(self) -> Dict[str, Any]:
        """Get detailed health status."""
        return {
            "service": "embeddings",
            "url": self.service_url,
            "model": self.model,
            "available": not self._is_circuit_open(),
            "cache_size": len(self._cache),
            "consecutive_failures": self._consecutive_failures,
            "timeout": self.timeout,
        }