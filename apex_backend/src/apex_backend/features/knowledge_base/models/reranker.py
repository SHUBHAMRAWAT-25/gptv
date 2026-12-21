"""
Reranker (bge-m3 reranker) configured by the generic ``RERANK_SERVICE_URL`` / ``RERANK_MODEL`` /
``RERANK_API_KEY`` keys. Same contract the helpdesk uses against the NSE gateway.

Request:  POST {url}  {"query": str, "documents": [str, ...], "model": "bge-m3-reranker"}
Response: {"results": [{"index": i, "relevance_score": float}, ...]}

If ``RERANK_SERVICE_URL`` is not set or the call fails, the search order is kept (agreed fallback).
"""

from __future__ import annotations

import logging
from typing import List, Optional, Sequence

import httpx

from ..config import KnowledgeBaseSettings

logger = logging.getLogger(__name__)


class Reranker:
    def __init__(self, settings: KnowledgeBaseSettings, client: Optional[httpx.Client] = None) -> None:
        self._url = settings.rerank_url
        self._model = settings.rerank_model
        self._headers = {"Content-Type": "application/json"}
        if settings.rerank_api_key:
            self._headers["Authorization"] = f"Bearer {settings.rerank_api_key}"
        self._client = client or httpx.Client(timeout=settings.request_timeout_s)

    @property
    def available(self) -> bool:
        return bool(self._url)

    def order(self, query: str, documents: Sequence[str]) -> List[int]:
        """Indices of ``documents`` best-first. Falls back to the given order on any problem."""
        fallback = list(range(len(documents)))
        if not self._url or len(documents) < 2:
            return fallback
        try:
            r = self._client.post(
                self._url,
                headers=self._headers,
                json={"query": query, "documents": list(documents), "model": self._model},
            )
            if r.status_code != 200:
                logger.warning("[knowledge_base] rerank HTTP %s; keeping search order", r.status_code)
                return fallback
            results = r.json().get("results") or []
            scored = []
            for item in results:
                idx = item.get("index")
                if isinstance(idx, int) and 0 <= idx < len(documents):
                    scored.append((float(item.get("relevance_score", item.get("score", 0.0))), idx))
            if not scored:
                return fallback
            scored.sort(key=lambda t: t[0], reverse=True)
            seen = {i for _, i in scored}
            return [i for _, i in scored] + [i for i in fallback if i not in seen]
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("[knowledge_base] rerank failed (%s); keeping search order", type(exc).__name__)
            return fallback
