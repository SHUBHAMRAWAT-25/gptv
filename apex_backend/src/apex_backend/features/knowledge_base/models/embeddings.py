"""
Embeddings through the existing ``episodic_memory.embeddings_client.EmbeddingsClient``.

No HTTP code here: the client already reads ``EMBEDDINGS_SERVICE_URL`` / ``EMBEDDINGS_MODEL`` /
``EMBEDDINGS_API_KEY`` and handles retries, caching and the response formats. This adapter
only runs it from synchronous code (chat worker thread, sync CLI), one event loop per call.
"""

from __future__ import annotations

import asyncio
from typing import List, Sequence

from apex_backend.episodic_memory.embeddings_client import EmbeddingsClient


class EmbeddingError(RuntimeError):
    pass


async def _embed_all(texts: Sequence[str]) -> List[List[float]]:
    client = EmbeddingsClient()
    await client.start()
    try:
        return [await client.generate_embedding(t) for t in texts]
    finally:
        await client.stop()


def embed_texts(texts: Sequence[str]) -> List[List[float]]:
    """Embed in order; raises EmbeddingError if any text fails (never returns partial results)."""
    if not texts:
        return []
    try:
        vectors = asyncio.run(_embed_all(list(texts)))
    except Exception as exc:  # the client raises several types; callers need one
        raise EmbeddingError(f"embedding failed: {type(exc).__name__}: {exc}") from exc
    if any(not v for v in vectors):
        raise EmbeddingError("embedding service returned an empty vector")
    return [list(map(float, v)) for v in vectors]
