"""
Knowledge Base (flag ``KNOWLEDGE_BASE_ENABLED``, default off).

A retrieval knowledge base over Qdrant. Sources plug in under ``sources/``; the first is
NSE circulars (``sources/nse_circulars``), ingested by the daily ``ingest.sync`` job.

Entry points (each guarded, nothing heavy is imported from here):
  * ``main.py``          mounts ``router`` (GET /knowledge-base/status, /stats) when enabled.
  * ``chat/agent_thread`` answers turns where ``wants_knowledge_base(hint)`` is true via
                          ``service.run_chat_turn``.
  * ``python -m apex_backend.features.knowledge_base.ingest.sync``  daily ingestion.
"""

from .config import KnowledgeBaseSettings, get_knowledge_base_settings
from .intent import KNOWLEDGE_BASE_HINT, is_knowledge_base_hint, wants_knowledge_base

__all__ = [
    "KNOWLEDGE_BASE_HINT",
    "KnowledgeBaseSettings",
    "get_knowledge_base_settings",
    "is_knowledge_base_hint",
    "wants_knowledge_base",
]
