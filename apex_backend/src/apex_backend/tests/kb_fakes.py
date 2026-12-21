"""In-memory fakes for Knowledge Base tests (no Qdrant, no network, no LLM)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from apex_backend.features.knowledge_base.store.qdrant_store import ChunkRecord


def _matches(payload: Dict[str, Any], flt) -> bool:
    if flt is None:
        return True
    for cond in flt.must or []:
        val = payload.get(cond.key)
        if cond.range is not None:
            if val is None:
                return False
            if cond.range.gte is not None and val < cond.range.gte:
                return False
            if cond.range.lte is not None and val > cond.range.lte:
                return False
            continue
        m = cond.match
        if hasattr(m, "any") and getattr(m, "any", None) is not None:
            if val not in m.any:
                return False
        elif val != m.value:
            return False
    return True


class FakeStore:
    def __init__(self) -> None:
        self.points: Dict[str, Dict[str, Any]] = {}
        self.deleted: List[str] = []
        self.dim: Optional[int] = None
        self.client = None
        self.search_order: Optional[List[str]] = None

    # write
    def ensure_collection(self, dim: int) -> None:
        self.dim = dim

    def upsert(self, points) -> None:
        for p in points:
            self.points[p.id] = dict(p.payload)

    def delete_doc(self, source: str, doc_key: str) -> None:
        self.deleted.append(doc_key)
        self.points = {
            k: v for k, v in self.points.items() if not (v.get("source") == source and v.get("doc_key") == doc_key)
        }

    # read
    def exists(self) -> bool:
        return bool(self.points)

    def _rows(self, flt) -> List[ChunkRecord]:
        return [ChunkRecord(k, 0.0, v) for k, v in self.points.items() if _matches(v, flt)]

    def find_doc_keys(self, flt, limit: int = 5) -> List[str]:
        keys: List[str] = []
        for r in self._rows(flt):
            if r.payload["doc_key"] not in keys:
                keys.append(r.payload["doc_key"])
        return keys[:limit]

    def doc_chunks(self, source: str, doc_key: str, cap: int = 2000) -> List[ChunkRecord]:
        rows = [r for r in self._rows(None) if r.payload.get("doc_key") == doc_key]
        return sorted(rows, key=lambda r: r.payload["chunk_index"])

    def list_docs(self, flt, limit: int = 50) -> List[ChunkRecord]:
        rows = [r for r in self._rows(flt) if r.payload.get("chunk_index") == 0]
        return sorted(rows, key=lambda r: r.payload.get("date_int", 0), reverse=True)[:limit]

    def hybrid_search(self, dense, sparse, limit, query_filter=None) -> List[ChunkRecord]:
        rows = self._rows(query_filter)
        if self.search_order:
            order = {k: i for i, k in enumerate(self.search_order)}
            rows.sort(key=lambda r: order.get(r.id, 10**6))
        return rows[:limit]

    def retrieve(self, ids) -> List[ChunkRecord]:
        return [ChunkRecord(i, 0.0, self.points[i]) for i in ids if i in self.points]

    def facet(self, key: str, limit: int = 500) -> List[str]:
        return sorted({str(v.get(key)) for v in self.points.values() if v.get(key)})

    def count(self, flt=None) -> int:
        return len(self._rows(flt))


class FakeRegistry:
    def __init__(self) -> None:
        self.docs: Dict[str, Dict[str, Any]] = {}
        self.state: Dict[str, Dict[str, Any]] = {}

    def get(self, source, doc_key):
        return dict(self.docs[doc_key]) if doc_key in self.docs else None

    def mark_done(self, source, doc_key, *, file_url, file_hash, chunk_count, meta):
        self.docs[doc_key] = {
            "source": source, "doc_key": doc_key, "status": "done", "file_url": file_url,
            "file_hash": file_hash, "chunk_count": chunk_count, "attempts": 0, "meta": meta,
        }

    def mark_failed(self, source, doc_key, *, error, meta):
        prev = self.docs.get(doc_key, {})
        attempts = int(prev.get("attempts") or 0) + 1
        rec = {**prev, "source": source, "doc_key": doc_key, "attempts": attempts, "last_error": error, "meta": meta}
        if prev.get("status") != "done":
            rec["status"] = "failed"
        self.docs[doc_key] = rec
        return attempts

    def failed(self, source, max_attempts, limit=500):
        return [d for d in self.docs.values() if d.get("status") == "failed" and d["attempts"] < max_attempts]

    def get_state(self, source):
        return dict(self.state.get(source, {}))

    def set_last_success(self, source, day_iso):
        self.state[source] = {"last_success_date": day_iso}


def fake_embed(texts):
    return [[float(len(t) % 7), 1.0, 0.5] for t in texts]
