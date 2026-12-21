"""
Knowledge Base configuration.

Read from the environment at call time, so values loaded by ``env_bootstrap`` (llm.env /
APEX_ENV_FILE) apply without import-order concerns, and switching ``KNOWLEDGE_BASE_ENABLED``
off stops chat use without a restart.

Shared services use the keys that already exist in the env file, no duplicates:
  * Qdrant      ``QDRANT_URL`` / ``QDRANT_API_KEY`` (same server as episodic memory,
                separate collections ``knowledge_base`` + ``knowledge_base_registry``)
  * Embeddings  ``EMBEDDINGS_SERVICE_URL`` / ``EMBEDDINGS_MODEL`` / ``EMBEDDINGS_API_KEY``
                via ``episodic_memory.embeddings_client.EmbeddingsClient``
  * LLM         ``LLM_*`` via ``libs.llm.client``
  * Reranker    ``RERANK_SERVICE_URL`` / ``RERANK_MODEL`` / ``RERANK_API_KEY`` (generic keys)
Only feature behaviour is prefixed ``KNOWLEDGE_BASE_``. See
``apex_backend/scripts/knowledge_base/knowledge_base_env.example``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple


def _env_str(name: str, default: str = "") -> str:
    raw = os.environ.get(name)
    return raw.strip() if raw is not None and raw.strip() else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int, minimum: int) -> int:
    raw = os.environ.get(name)
    try:
        value = int(raw) if raw is not None and raw.strip() else default
    except ValueError:
        value = default
    return max(minimum, value)


def _env_float(name: str, default: float, minimum: float) -> float:
    raw = os.environ.get(name)
    try:
        value = float(raw) if raw is not None and raw.strip() else default
    except ValueError:
        value = default
    return max(minimum, value)


_DEFAULT_ALLOWED_DOMAINS = "nseindia.com,nseindia.in"


@dataclass(frozen=True)
class KnowledgeBaseSettings:
    enabled: bool
    # Shared services (existing keys)
    qdrant_url: str
    qdrant_api_key: str
    rerank_url: str
    rerank_api_key: str
    rerank_model: str
    # Feature
    collection: str
    registry_collection: str
    request_timeout_s: float
    # Ingestion
    initial_days: int
    overlap_days: int
    max_attempts: int
    ocr_enabled: bool
    data_dir: str
    nse_base_url: str
    allowed_domains: Tuple[str, ...]
    max_download_mb: float
    chunk_chars: int
    chunk_overlap: int
    # Retrieval / answering
    search_candidates: int
    rerank_candidates: int
    top_k: int
    neighbor_window: int
    max_context_chars: int
    max_answer_tokens: int
    # Proxy for the NSE websites only ("" = no proxy of its own).
    nse_proxy_url: str = ""

    @property
    def configured(self) -> bool:
        """True when switched on and a Qdrant server is set."""
        return self.enabled and bool(self.qdrant_url)


def _nse_proxy_url() -> str:
    """Same keys as the NSE MCP scraper; both must be set."""
    host = _env_str("NSE_PROXY_HOST", "")
    port = _env_str("NSE_PROXY_PORT", "")
    return f"http://{host}:{port}" if host and port else ""


def _default_data_dir() -> str:
    return str(Path.home() / ".cache" / "apex" / "knowledge_base")


def get_knowledge_base_settings() -> KnowledgeBaseSettings:
    domains = tuple(
        d.strip().lower().lstrip(".")
        for d in _env_str("KNOWLEDGE_BASE_NSE_ALLOWED_DOMAINS", _DEFAULT_ALLOWED_DOMAINS).split(",")
        if d.strip()
    )
    return KnowledgeBaseSettings(
        enabled=_env_bool("KNOWLEDGE_BASE_ENABLED", False),
        qdrant_url=_env_str("QDRANT_URL").rstrip("/"),
        qdrant_api_key=_env_str("QDRANT_API_KEY"),
        rerank_url=_env_str("RERANK_SERVICE_URL"),
        rerank_api_key=_env_str("RERANK_API_KEY"),
        rerank_model=_env_str("RERANK_MODEL", "bge-m3-reranker"),
        collection=_env_str("KNOWLEDGE_BASE_COLLECTION", "knowledge_base"),
        registry_collection=_env_str("KNOWLEDGE_BASE_REGISTRY_COLLECTION", "knowledge_base_registry"),
        request_timeout_s=_env_float("KNOWLEDGE_BASE_REQUEST_TIMEOUT_S", 60.0, 5.0),
        initial_days=_env_int("KNOWLEDGE_BASE_INITIAL_DAYS", 7, 1),
        overlap_days=_env_int("KNOWLEDGE_BASE_OVERLAP_DAYS", 3, 0),
        max_attempts=_env_int("KNOWLEDGE_BASE_MAX_ATTEMPTS", 5, 1),
        ocr_enabled=_env_bool("KNOWLEDGE_BASE_OCR_ENABLED", False),
        data_dir=_env_str("KNOWLEDGE_BASE_DATA_DIR", _default_data_dir()),
        nse_proxy_url=_nse_proxy_url(),
        nse_base_url=_env_str("KNOWLEDGE_BASE_NSE_BASE_URL", "https://www.nseindia.com").rstrip("/"),
        allowed_domains=domains,
        max_download_mb=_env_float("KNOWLEDGE_BASE_MAX_DOWNLOAD_MB", 50.0, 1.0),
        chunk_chars=_env_int("KNOWLEDGE_BASE_CHUNK_CHARS", 1200, 300),
        chunk_overlap=_env_int("KNOWLEDGE_BASE_CHUNK_OVERLAP", 150, 0),
        search_candidates=_env_int("KNOWLEDGE_BASE_SEARCH_CANDIDATES", 40, 5),
        rerank_candidates=_env_int("KNOWLEDGE_BASE_RERANK_CANDIDATES", 30, 1),
        top_k=_env_int("KNOWLEDGE_BASE_TOP_K", 6, 1),
        neighbor_window=_env_int("KNOWLEDGE_BASE_NEIGHBOR_WINDOW", 1, 0),
        max_context_chars=_env_int("KNOWLEDGE_BASE_MAX_CONTEXT_CHARS", 24000, 2000),
        max_answer_tokens=_env_int("KNOWLEDGE_BASE_MAX_ANSWER_TOKENS", 1500, 128),
    )
