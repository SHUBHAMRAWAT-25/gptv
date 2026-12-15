"""Configuration for episodic memory components.

Reads settings from environment variables with sensible defaults.
Does NOT modify the existing llm.env file.
"""

import os
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class EpisodicMemoryConfig:
    """Configuration for episodic memory system.
    
    All values are read from environment variables to avoid
    modifying the existing llm.env configuration.
    """
    
    # Master toggle for episodic memory (default: enabled)
    semantic_search_enabled: bool = True

    # Legacy hardcoded Qdrant defaults retained for reference only:
    # qdrant_url: str = "http://devapexllm.nse.co.in:8080/qdrant"
    # qdrant_api_key: Optional[str] = None
    # qdrant_collection: str = "episodic_memory"
    # qdrant_vector_size: int = 768
    # qdrant_distance: str = "Cosine"
    # qdrant_health_check_interval_s: int = 30

    # Qdrant configuration loaded from the environment.
    qdrant_url: str = field(
        default_factory=lambda: os.environ.get(
            "QDRANT_URL", "http://127.0.0.1:6333"
        )
    )
    qdrant_api_key: Optional[str] = field(
        default_factory=lambda: os.environ.get("QDRANT_API_KEY") or None
    )
    qdrant_collection: str = field(
        default_factory=lambda: os.environ.get(
            "QDRANT_COLLECTION", "episodic_memory"
        )
    )
    qdrant_vector_size: int = field(
        default_factory=lambda: int(os.environ.get("QDRANT_VECTOR_SIZE", "1024"))
    )
    qdrant_distance: str = field(
        default_factory=lambda: os.environ.get("QDRANT_DISTANCE", "Cosine")
    )
    qdrant_health_check_interval_s: int = field(
        default_factory=lambda: int(
            os.environ.get("QDRANT_HEALTH_CHECK_INTERVAL_S", "30")
        )
    )

    # Legacy hardcoded embedding defaults retained for reference only:
    # embeddings_service_url: str = "http://devapexllm.nse.co.in:8080/embeddings/v1/embeddings"
    # embeddings_model: str = "bge-m3"
    # embeddings_timeout_s: int = 30
    # embeddings_max_retries: int = 3
    # embeddings_api_key: Optional[str] = None

    # Embeddings service configuration loaded from the environment.
    embeddings_service_url: str = field(
        default_factory=lambda: os.environ.get(
            "EMBEDDINGS_SERVICE_URL"
        )
    )
    embeddings_model: str = field(
        default_factory=lambda: os.environ.get("EMBEDDINGS_MODEL", "bge-m3")
    )
    embeddings_timeout_s: int = field(
        default_factory=lambda: int(os.environ.get("EMBEDDINGS_TIMEOUT_S", "30"))
    )
    embeddings_max_retries: int = field(
        default_factory=lambda: int(os.environ.get("EMBEDDINGS_MAX_RETRIES", "3"))
    )
    embeddings_api_key: Optional[str] = field(
        default_factory=lambda: os.environ.get("EMBEDDINGS_API_KEY") or None
    )
    
    # Oracle database configuration
    oracle_dsn: Optional[str] = None
    oracle_user: Optional[str] = None
    oracle_password: Optional[str] = None
    oracle_pool_size: int = 5
    oracle_min_connections: int = 1
    oracle_max_connections: int = 10
    
    # Memory retrieval settings
    memory_retrieval_timeout_s: int = 2
    memory_top_k: int = 5
    memory_similarity_threshold: float = 0.7
    memory_recent_summary_limit: int = 50

    # Memory ingestion settings
    memory_ingest_retry_count: int = 3
    memory_ingest_batch_size: int = 10

    # Memory summarization / persona extraction settings
    memory_summarization_enabled: bool = True
    memory_persona_max_facts: int = 30
    memory_extraction_max_chars: int = 6000
    memory_trivial_turn_min_chars: int = 12

    # Structured user-summary settings. These are separate from episodic
    # summarization because user facts must remain available even when
    # semantic search is disabled.
    summary_enabled: bool = True
    summary_session_ttl_s: int = 86400
    summary_persist_inactivity_s: int = 600

    # Skip episodic extraction for turns whose "analysis" may be fabricated:
    # files attached but no content-reading tool actually ran, or the
    # agent's own confidence score is too low to trust.
    memory_gate_unanalyzed_attachments: bool = True
    memory_min_confidence_to_summarize: float = 0.6  # 0 disables this check

    # Conversation-level consolidation (collapses per-turn summaries into one
    # summary once a conversation goes idle)
    memory_consolidation_enabled: bool = True
    memory_conversation_idle_s: int = 600
    memory_consolidation_sweep_interval_s: int = 300
    memory_consolidation_max_chars: int = 12000
    memory_consolidation_sweep_batch_size: int = 20

    # Delete raw turns after consolidation to save storage
    memory_delete_raw_turns_after_consolidation: bool = True

    # Semantic (embedding-distance) de-duplication of near-identical summaries
    memory_semantic_dedup_enabled: bool = True
    memory_dedup_similarity_threshold: float = 0.95

    # Stale-memory decay (soft, ranking-only) and TTL (hard delete)
    memory_decay_enabled: bool = True
    memory_decay_half_life_days: float = 90.0
    memory_ttl_days: int = 0  # 0 = disabled (no automatic deletion)

    # Hybrid lexical+vector retrieval (reranks Qdrant's vector candidates
    # using a lightweight keyword-overlap signal, no separate lexical index)
    memory_hybrid_retrieval_enabled: bool = True
    memory_hybrid_vector_weight: float = 0.75

    # Graceful degradation
    degradation_enabled: bool = True
    fallback_to_oracle_only: bool = True
    
    def __post_init__(self) -> None:
        """Load configuration from environment variables."""
        self.semantic_search_enabled = self._bool_env(
            "SEMANTIC_SEARCH_ENABLED", default=True
        )
        # Qdrant configuration - COMMENTED OUT for faster response
        # self.qdrant_url = os.environ.get(
        #     "QDRANT_URL", self.qdrant_url
        # )
        # self.qdrant_api_key = os.environ.get("QDRANT_API_KEY")
        # self.qdrant_collection = os.environ.get(
        #     "QDRANT_COLLECTION", self.qdrant_collection
        # )
        # self.qdrant_vector_size = int(
        #     os.environ.get("QDRANT_VECTOR_SIZE", str(self.qdrant_vector_size))
        # )
        # self.qdrant_distance = os.environ.get(
        #     "QDRANT_DISTANCE", self.qdrant_distance
        # )
        # self.qdrant_health_check_interval_s = int(
        #     os.environ.get(
        #         "QDRANT_HEALTH_CHECK_INTERVAL_S",
        #         str(self.qdrant_health_check_interval_s),
        #     )
        # )
        # Embeddings service configuration - COMMENTED OUT for faster response
        # self.embeddings_service_url = os.environ.get(
        #     "EMBEDDINGS_SERVICE_URL", self.embeddings_service_url
        # )
        # self.embeddings_model = os.environ.get(
        #     "EMBEDDINGS_MODEL", self.embeddings_model
        # )
        # self.embeddings_timeout_s = int(
        #     os.environ.get(
        #         "EMBEDDINGS_TIMEOUT_S", str(self.embeddings_timeout_s)
        #     )
        # )
        # self.embeddings_max_retries = int(
        #     os.environ.get(
        #         "EMBEDDINGS_MAX_RETRIES", str(self.embeddings_max_retries)
        #     )
        # )
        # self.embeddings_api_key = os.environ.get("EMBEDDINGS_API_KEY")
        self.oracle_dsn = os.environ.get("ORACLE_DSN") or os.environ.get(
            "DATABASE_URL"
        )
        self.oracle_user = os.environ.get("ORACLE_USER")
        self.oracle_password = os.environ.get("ORACLE_PASSWORD")
        self.oracle_pool_size = int(
            os.environ.get("ORACLE_POOL_SIZE", str(self.oracle_pool_size))
        )
        self.oracle_min_connections = int(
            os.environ.get(
                "ORACLE_MIN_CONNECTIONS", str(self.oracle_min_connections)
            )
        )
        self.oracle_max_connections = int(
            os.environ.get(
                "ORACLE_MAX_CONNECTIONS", str(self.oracle_max_connections)
            )
        )
        self.memory_retrieval_timeout_s = int(
            os.environ.get(
                "MEMORY_RETRIEVAL_TIMEOUT_S",
                str(self.memory_retrieval_timeout_s),
            )
        )
        self.memory_top_k = int(
            os.environ.get("MEMORY_TOP_K", str(self.memory_top_k))
        )
        self.memory_similarity_threshold = float(
            os.environ.get(
                "MEMORY_SIMILARITY_THRESHOLD",
                str(self.memory_similarity_threshold),
            )
        )
        self.memory_recent_summary_limit = int(
            os.environ.get(
                "MEMORY_RECENT_SUMMARY_LIMIT",
                str(self.memory_recent_summary_limit),
            )
        )
        self.memory_ingest_retry_count = int(
            os.environ.get(
                "MEMORY_INGEST_RETRY_COUNT",
                str(self.memory_ingest_retry_count),
            )
        )
        self.memory_ingest_batch_size = int(
            os.environ.get(
                "MEMORY_INGEST_BATCH_SIZE",
                str(self.memory_ingest_batch_size),
            )
        )
        self.memory_summarization_enabled = self._bool_env(
            "MEMORY_SUMMARIZATION_ENABLED", default=True
        )
        self.memory_persona_max_facts = int(
            os.environ.get(
                "MEMORY_PERSONA_MAX_FACTS", str(self.memory_persona_max_facts)
            )
        )
        self.memory_extraction_max_chars = int(
            os.environ.get(
                "MEMORY_EXTRACTION_MAX_CHARS",
                str(self.memory_extraction_max_chars),
            )
        )
        self.memory_trivial_turn_min_chars = int(
            os.environ.get(
                "MEMORY_TRIVIAL_TURN_MIN_CHARS",
                str(self.memory_trivial_turn_min_chars),
            )
        )
        self.summary_enabled = self._bool_env(
            "SUMMARY_ENABLED", default=self.summary_enabled
        )
        self.summary_session_ttl_s = int(
            os.environ.get(
                "SUMMARY_SESSION_TTL_S", str(self.summary_session_ttl_s)
            )
        )
        self.summary_persist_inactivity_s = int(
            os.environ.get(
                "SUMMARY_PERSIST_INACTIVITY_S",
                str(self.summary_persist_inactivity_s),
            )
        )
        self.memory_gate_unanalyzed_attachments = self._bool_env(
            "MEMORY_GATE_UNANALYZED_ATTACHMENTS", default=True
        )
        self.memory_min_confidence_to_summarize = float(
            os.environ.get(
                "MEMORY_MIN_CONFIDENCE_TO_SUMMARIZE",
                str(self.memory_min_confidence_to_summarize),
            )
        )
        self.memory_consolidation_enabled = self._bool_env(
            "MEMORY_CONSOLIDATION_ENABLED", default=True
        )
        self.memory_conversation_idle_s = int(
            os.environ.get(
                "MEMORY_CONVERSATION_IDLE_S", str(self.memory_conversation_idle_s)
            )
        )
        self.memory_consolidation_sweep_interval_s = int(
            os.environ.get(
                "MEMORY_CONSOLIDATION_SWEEP_INTERVAL_S",
                str(self.memory_consolidation_sweep_interval_s),
            )
        )
        self.memory_consolidation_max_chars = int(
            os.environ.get(
                "MEMORY_CONSOLIDATION_MAX_CHARS",
                str(self.memory_consolidation_max_chars),
            )
        )
        self.memory_consolidation_sweep_batch_size = int(
            os.environ.get(
                "MEMORY_CONSOLIDATION_SWEEP_BATCH_SIZE",
                str(self.memory_consolidation_sweep_batch_size),
            )
        )
        self.memory_delete_raw_turns_after_consolidation = self._bool_env(
            "MEMORY_DELETE_RAW_TURNS_AFTER_CONSOLIDATION", default=True
        )
        self.memory_semantic_dedup_enabled = self._bool_env(
            "MEMORY_SEMANTIC_DEDUP_ENABLED", default=True
        )
        self.memory_dedup_similarity_threshold = float(
            os.environ.get(
                "MEMORY_DEDUP_SIMILARITY_THRESHOLD",
                str(self.memory_dedup_similarity_threshold),
            )
        )
        self.memory_decay_enabled = self._bool_env(
            "MEMORY_DECAY_ENABLED", default=True
        )
        self.memory_decay_half_life_days = float(
            os.environ.get(
                "MEMORY_DECAY_HALF_LIFE_DAYS",
                str(self.memory_decay_half_life_days),
            )
        )
        self.memory_ttl_days = int(
            os.environ.get("MEMORY_TTL_DAYS", str(self.memory_ttl_days))
        )
        self.memory_hybrid_retrieval_enabled = self._bool_env(
            "MEMORY_HYBRID_RETRIEVAL_ENABLED", default=True
        )
        self.memory_hybrid_vector_weight = float(
            os.environ.get(
                "MEMORY_HYBRID_VECTOR_WEIGHT",
                str(self.memory_hybrid_vector_weight),
            )
        )
        self.degradation_enabled = self._bool_env(
            "DEGRADATION_ENABLED", default=True
        )
        self.fallback_to_oracle_only = self._bool_env(
            "FALLBACK_TO_ORACLE_ONLY", default=True
        )
    
    @classmethod
    def from_env(cls) -> "EpisodicMemoryConfig":
        """Create configuration from environment variables."""
        return cls()
    
    @classmethod
    def disabled(cls) -> "EpisodicMemoryConfig":
        """Create a disabled configuration for graceful degradation."""
        config = cls()
        config.semantic_search_enabled = False
        config.summary_enabled = False
        return config
    
    @staticmethod
    def _bool_env(key: str, default: bool = True) -> bool:
        """Parse a boolean environment variable."""
        val = os.environ.get(key)
        if val is None:
            return default
        return val.strip().lower() in ("1", "true", "yes", "on")
