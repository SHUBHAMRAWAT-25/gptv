"""
Knowledge Base HTTP routes. Mounted by ``main.py`` only while ``KNOWLEDGE_BASE_ENABLED`` is on
(with the flag off they return 404, which the frontend treats as "hide the item").

  GET /knowledge-base/status  → {"enabled": bool, "configured": bool}   (cheap, no external calls)
  GET /knowledge-base/stats   → index size and last sync, for checking the daily job
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .config import get_knowledge_base_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/knowledge-base", tags=["knowledge-base"])


@router.get("/status")
def knowledge_base_status():
    s = get_knowledge_base_settings()
    return {"enabled": s.enabled, "configured": s.configured}


@router.get("/stats")
def knowledge_base_stats():
    s = get_knowledge_base_settings()
    if not s.configured:
        return JSONResponse({"enabled": s.enabled, "configured": False}, status_code=503)
    try:
        from .retrieval import SOURCE
        from .store.qdrant_store import KnowledgeStore
        from .store.registry import Registry

        store = KnowledgeStore(s)
        registry = Registry(s, client=store.client)
        state = registry.get_state(SOURCE)
        return {
            "enabled": True,
            "configured": True,
            "collection": s.collection,
            "chunks": store.count(),
            "circulars": registry.count(SOURCE, "done"),
            "failed": registry.count(SOURCE, "failed"),
            "last_success_date": state.get("last_success_date"),
            "last_sync_at": state.get("updated_at"),
        }
    except Exception as exc:
        logger.warning("[knowledge_base] stats failed: %s", type(exc).__name__)
        return JSONResponse({"enabled": True, "configured": True, "error": "unavailable"}, status_code=503)
