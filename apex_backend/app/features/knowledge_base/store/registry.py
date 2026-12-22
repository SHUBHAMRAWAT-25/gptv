"""
Ingest registry in Qdrant (``KNOWLEDGE_BASE_REGISTRY_COLLECTION``, default
``knowledge_base_registry``): one point per document plus one state point per source.

Kept in Qdrant (not a local file) so pointing ``QDRANT_URL`` at another server can never leave
a stale local record claiming documents are already indexed there.

Document record payload: kind="doc", source, doc_key, status ("done"|"failed"), file_url,
file_hash, chunk_count, attempts, last_error, updated_at, meta (source metadata for retries).
State payload: kind="state", source, last_success_date (ISO), updated_at.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..config import KnowledgeBaseSettings
from .qdrant_store import make_qdrant_client

_NS = uuid.UUID("0b6f2d4e-3c1a-4f8e-9d2b-7a6c5e4d3b21")
_VEC = [1.0]  # registry needs no search; a 1-dim placeholder vector keeps the collection simple


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _doc_id(source: str, doc_key: str) -> str:
    return str(uuid.uuid5(_NS, f"doc|{source}|{doc_key}"))


def _state_id(source: str) -> str:
    return str(uuid.uuid5(_NS, f"state|{source}"))


class Registry:
    def __init__(self, settings: KnowledgeBaseSettings, client=None) -> None:
        self.collection = settings.registry_collection
        self._client = client or make_qdrant_client(settings)
        self._ready = False

    def ensure(self) -> None:
        if self._ready:
            return
        from qdrant_client import models as m

        if not self._client.collection_exists(self.collection):
            self._client.create_collection(
                collection_name=self.collection,
                vectors_config=m.VectorParams(size=1, distance=m.Distance.DOT),
            )
        for name in ("kind", "source", "status"):
            try:
                self._client.create_payload_index(
                    self.collection, field_name=name, field_schema=m.PayloadSchemaType.KEYWORD, wait=True
                )
            except Exception:
                pass
        self._ready = True

    # ── Documents ─────────────────────────────────────────────────────────────
    def get(self, source: str, doc_key: str) -> Optional[Dict[str, Any]]:
        self.ensure()
        pts = self._client.retrieve(self.collection, ids=[_doc_id(source, doc_key)], with_payload=True)
        return dict(pts[0].payload or {}) if pts else None

    def mark_done(
        self, source: str, doc_key: str, *, file_url: str, file_hash: str, chunk_count: int, meta: Dict[str, Any]
    ) -> None:
        self._put(
            _doc_id(source, doc_key),
            {
                "kind": "doc",
                "source": source,
                "doc_key": doc_key,
                "status": "done",
                "file_url": file_url,
                "file_hash": file_hash,
                "chunk_count": chunk_count,
                "attempts": 0,
                "last_error": "",
                "meta": meta,
                "updated_at": _now(),
            },
        )

    def mark_failed(self, source: str, doc_key: str, *, error: str, meta: Dict[str, Any]) -> int:
        prev = self.get(source, doc_key) or {}
        attempts = int(prev.get("attempts") or 0) + 1
        payload = {
            **prev,
            "kind": "doc",
            "source": source,
            "doc_key": doc_key,
            "attempts": attempts,
            "last_error": error[:500],
            "meta": meta,
            "updated_at": _now(),
        }
        # A previously indexed document stays "done" (its old chunks are still served).
        if prev.get("status") != "done":
            payload["status"] = "failed"
        self._put(_doc_id(source, doc_key), payload)
        return attempts

    def failed(self, source: str, max_attempts: int, limit: int = 500) -> List[Dict[str, Any]]:
        from qdrant_client import models as m

        self.ensure()
        flt = m.Filter(
            must=[
                m.FieldCondition(key="kind", match=m.MatchValue(value="doc")),
                m.FieldCondition(key="source", match=m.MatchValue(value=source)),
                m.FieldCondition(key="status", match=m.MatchValue(value="failed")),
            ]
        )
        pts, _ = self._client.scroll(self.collection, scroll_filter=flt, limit=limit, with_payload=True)
        return [dict(p.payload) for p in pts if int((p.payload or {}).get("attempts") or 0) < max_attempts]

    def count(self, source: str, status: str) -> int:
        from qdrant_client import models as m

        self.ensure()
        flt = m.Filter(
            must=[
                m.FieldCondition(key="kind", match=m.MatchValue(value="doc")),
                m.FieldCondition(key="source", match=m.MatchValue(value=source)),
                m.FieldCondition(key="status", match=m.MatchValue(value=status)),
            ]
        )
        return int(self._client.count(self.collection, count_filter=flt, exact=True).count)

    # ── Sync state ────────────────────────────────────────────────────────────
    def get_state(self, source: str) -> Dict[str, Any]:
        self.ensure()
        pts = self._client.retrieve(self.collection, ids=[_state_id(source)], with_payload=True)
        return dict(pts[0].payload or {}) if pts else {}

    def set_last_success(self, source: str, day_iso: str) -> None:
        self._put(
            _state_id(source),
            {"kind": "state", "source": source, "last_success_date": day_iso, "updated_at": _now()},
        )

    def _put(self, point_id: str, payload: Dict[str, Any]) -> None:
        from qdrant_client import models as m

        self.ensure()
        self._client.upsert(
            self.collection, points=[m.PointStruct(id=point_id, vector=_VEC, payload=payload)], wait=True
        )
