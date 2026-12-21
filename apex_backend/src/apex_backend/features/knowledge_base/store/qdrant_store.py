"""
Chunk collection in Qdrant (``KNOWLEDGE_BASE_COLLECTION``, default ``knowledge_base``).

Each point is one chunk with a named dense vector ``dense`` (bge-m3, cosine) and a named sparse
vector ``sparse`` (keyword weights, IDF applied by Qdrant), plus payload: source, doc_key,
display_no, circ_number, department, dept_code, category, subject, date, date_int, file_url,
part, chunk_index, chunk_count, page, kind, text.

Point ids are derived from (source, doc_key, part, chunk_index), so a rerun overwrites the same
points instead of adding copies, and neighbouring chunks can be fetched by id without a search.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from ..config import KnowledgeBaseSettings

logger = logging.getLogger(__name__)

DENSE = "dense"
SPARSE = "sparse"
_ID_NAMESPACE = uuid.UUID("6f3c1f0e-8a7d-4c2b-9b1e-5a4d3c2b1a00")

# Payload fields used in filters / ordering.
_KEYWORD_INDEXES = ("source", "doc_key", "display_no", "circ_number", "department", "dept_code", "category", "part")
_INTEGER_INDEXES = ("date_int", "chunk_index")


def make_qdrant_client(settings: KnowledgeBaseSettings):
    """QdrantClient for ``QDRANT_URL``; a path such as ``http://host:8080/qdrant`` becomes a prefix."""
    from qdrant_client import QdrantClient

    if not settings.qdrant_url:
        raise RuntimeError("QDRANT_URL is not set")
    u = urlparse(settings.qdrant_url)
    https = u.scheme == "https"
    port = u.port or (443 if https else 80)
    prefix = u.path.strip("/") or None
    return QdrantClient(
        host=u.hostname,
        port=port,
        https=https,
        prefix=prefix,
        api_key=settings.qdrant_api_key or None,
        timeout=int(settings.request_timeout_s),
        prefer_grpc=False,
    )


def chunk_point_id(source: str, doc_key: str, part: str, chunk_index: int) -> str:
    return str(uuid.uuid5(_ID_NAMESPACE, f"{source}|{doc_key}|{part}|{chunk_index}"))


@dataclass
class ChunkRecord:
    id: str
    score: float
    payload: Dict[str, Any]

    @property
    def text(self) -> str:
        return str(self.payload.get("text") or "")


@dataclass
class ChunkPoint:
    id: str
    dense: List[float]
    sparse: Tuple[List[int], List[float]]
    payload: Dict[str, Any]


def date_to_int(d: date) -> int:
    return d.year * 10000 + d.month * 100 + d.day


class KnowledgeStore:
    def __init__(self, settings: KnowledgeBaseSettings, client=None) -> None:
        self.settings = settings
        self.collection = settings.collection
        self._client = client or make_qdrant_client(settings)

    @property
    def client(self):
        return self._client

    # ── Collection ────────────────────────────────────────────────────────────
    def exists(self) -> bool:
        return bool(self._client.collection_exists(self.collection))

    def ensure_collection(self, dim: int) -> None:
        from qdrant_client import models as m

        if not self.exists():
            self._client.create_collection(
                collection_name=self.collection,
                vectors_config={DENSE: m.VectorParams(size=dim, distance=m.Distance.COSINE)},
                sparse_vectors_config={SPARSE: m.SparseVectorParams(modifier=m.Modifier.IDF)},
            )
            logger.info("[knowledge_base] created collection %s (dim=%s)", self.collection, dim)
        else:
            info = self._client.get_collection(self.collection)
            vectors = info.config.params.vectors
            have = vectors[DENSE].size if isinstance(vectors, dict) else getattr(vectors, "size", None)
            if have and have != dim:
                raise RuntimeError(
                    f"collection {self.collection} has dense size {have} but embeddings are {dim}; "
                    "use a new KNOWLEDGE_BASE_COLLECTION name after changing the embedding model"
                )
        for name in _KEYWORD_INDEXES:
            self._index(name, m.PayloadSchemaType.KEYWORD)
        for name in _INTEGER_INDEXES:
            self._index(name, m.PayloadSchemaType.INTEGER)

    def _index(self, name: str, schema) -> None:
        try:
            self._client.create_payload_index(self.collection, field_name=name, field_schema=schema, wait=True)
        except Exception as exc:  # already exists → fine
            logger.debug("[knowledge_base] payload index %s: %s", name, exc)

    # ── Write ─────────────────────────────────────────────────────────────────
    def upsert(self, points: Sequence[ChunkPoint], batch_size: int = 64) -> None:
        from qdrant_client import models as m

        for start in range(0, len(points), batch_size):
            batch = [
                m.PointStruct(
                    id=p.id,
                    vector={
                        DENSE: p.dense,
                        SPARSE: m.SparseVector(indices=p.sparse[0], values=p.sparse[1]),
                    },
                    payload=p.payload,
                )
                for p in points[start : start + batch_size]
            ]
            self._client.upsert(self.collection, points=batch, wait=True)

    def delete_doc(self, source: str, doc_key: str) -> None:
        from qdrant_client import models as m

        if not self.exists():
            return
        self._client.delete(
            self.collection,
            points_selector=m.FilterSelector(filter=build_filter(source=source, doc_keys=[doc_key])),
            wait=True,
        )

    # ── Read ──────────────────────────────────────────────────────────────────
    def hybrid_search(
        self,
        dense: List[float],
        sparse: Tuple[List[int], List[float]],
        limit: int,
        query_filter=None,
    ) -> List[ChunkRecord]:
        from qdrant_client import models as m

        if not self.exists():
            return []
        per_branch = max(limit, self.settings.search_candidates)
        prefetch = [m.Prefetch(query=dense, using=DENSE, limit=per_branch, filter=query_filter)]
        if sparse[0]:
            prefetch.append(
                m.Prefetch(
                    query=m.SparseVector(indices=sparse[0], values=sparse[1]),
                    using=SPARSE,
                    limit=per_branch,
                    filter=query_filter,
                )
            )
        res = self._client.query_points(
            self.collection,
            prefetch=prefetch,
            query=m.FusionQuery(fusion=m.Fusion.RRF),
            limit=limit,
            with_payload=True,
        )
        return [ChunkRecord(str(p.id), float(p.score or 0.0), p.payload or {}) for p in res.points]

    def retrieve(self, ids: Iterable[str]) -> List[ChunkRecord]:
        ids = list(dict.fromkeys(ids))
        if not ids or not self.exists():
            return []
        pts = self._client.retrieve(self.collection, ids=ids, with_payload=True)
        return [ChunkRecord(str(p.id), 0.0, p.payload or {}) for p in pts]

    def doc_chunks(self, source: str, doc_key: str, cap: int = 2000) -> List[ChunkRecord]:
        """Every chunk of one document, in reading order (main part first, then annexures)."""
        out = self._scroll(build_filter(source=source, doc_keys=[doc_key]), cap)
        out.sort(key=lambda r: int(r.payload.get("chunk_index") or 0))
        return out

    def find_doc_keys(self, query_filter, limit: int = 5) -> List[str]:
        keys: List[str] = []
        for r in self._scroll(query_filter, 200):
            k = r.payload.get("doc_key")
            if k and k not in keys:
                keys.append(k)
                if len(keys) >= limit:
                    break
        return keys

    def list_docs(self, query_filter, limit: int = 50) -> List[ChunkRecord]:
        """First chunk of each matching document, newest first (one row per circular)."""
        from qdrant_client import models as m

        if not self.exists():
            return []
        flt = merge_filters(query_filter, build_filter(chunk_index=0))
        pts, _ = self._client.scroll(
            self.collection,
            scroll_filter=flt,
            limit=limit,
            with_payload=True,
            with_vectors=False,
            order_by=m.OrderBy(key="date_int", direction=m.Direction.DESC),
        )
        return [ChunkRecord(str(p.id), 0.0, p.payload or {}) for p in pts]

    def facet(self, key: str, limit: int = 500) -> List[str]:
        if not self.exists():
            return []
        res = self._client.facet(self.collection, key=key, limit=limit, exact=False)
        return [str(h.value) for h in res.hits if h.value]

    def count(self, query_filter=None) -> int:
        if not self.exists():
            return 0
        return int(self._client.count(self.collection, count_filter=query_filter, exact=True).count)

    def _scroll(self, query_filter, cap: int) -> List[ChunkRecord]:
        if not self.exists():
            return []
        out: List[ChunkRecord] = []
        offset = None
        while len(out) < cap:
            pts, offset = self._client.scroll(
                self.collection,
                scroll_filter=query_filter,
                limit=min(256, cap - len(out)),
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            out.extend(ChunkRecord(str(p.id), 0.0, p.payload or {}) for p in pts)
            if offset is None:
                break
        return out


def build_filter(
    *,
    source: Optional[str] = None,
    doc_keys: Optional[Sequence[str]] = None,
    display_nos: Optional[Sequence[str]] = None,
    circ_number: Optional[str] = None,
    dept_codes: Optional[Sequence[str]] = None,
    departments: Optional[Sequence[str]] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    chunk_index: Optional[int] = None,
):
    from qdrant_client import models as m

    must: List[Any] = []
    if source:
        must.append(m.FieldCondition(key="source", match=m.MatchValue(value=source)))
    if doc_keys:
        must.append(m.FieldCondition(key="doc_key", match=m.MatchAny(any=list(doc_keys))))
    if display_nos:
        must.append(m.FieldCondition(key="display_no", match=m.MatchAny(any=list(display_nos))))
    if circ_number:
        must.append(m.FieldCondition(key="circ_number", match=m.MatchValue(value=circ_number)))
    if dept_codes:
        must.append(m.FieldCondition(key="dept_code", match=m.MatchAny(any=list(dept_codes))))
    if departments:
        must.append(m.FieldCondition(key="department", match=m.MatchAny(any=list(departments))))
    if date_from or date_to:
        must.append(
            m.FieldCondition(
                key="date_int",
                range=m.Range(
                    gte=date_to_int(date_from) if date_from else None,
                    lte=date_to_int(date_to) if date_to else None,
                ),
            )
        )
    if chunk_index is not None:
        must.append(m.FieldCondition(key="chunk_index", match=m.MatchValue(value=chunk_index)))
    return m.Filter(must=must) if must else None


def merge_filters(*filters):
    from qdrant_client import models as m

    must: List[Any] = []
    for f in filters:
        if f is not None and f.must:
            must.extend(f.must)
    return m.Filter(must=must) if must else None
