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
    
    # Memory ingestion settings
    memory_ingest_retry_count: int = 3
    memory_ingest_batch_size: int = 10

    # Memory summarization / persona extraction settings
    memory_summarization_enabled: bool = True
    memory_persona_max_facts: int = 300
    # Earlier conversation summaries read from Oracle per turn when the
    # hybrid conversation-summary store is off; they are only candidates for
    # a consent offer (past_context.py), never injected unasked.
    memory_recent_summary_limit: int = 20
    memory_extraction_max_chars: int = 60000
    memory_trivial_turn_min_chars: int = 1200000

    # Structured user-summary settings. These are separate from episodic
    # summarization because user facts must remain available even when
    # semantic search is disabled.
    summary_enabled: bool = True
    summary_session_ttl_s: int = 86400
    summary_persist_inactivity_s: int = 30

    # Hybrid profile storage (summary_store.py): Redis holds the active
    # profile, Oracle EM_USER_SUMMARY is the durable copy written in the
    # background. Off by default; read the rollback notes in summary_store.py
    # before turning it off again after it has been on.
    summary_hybrid_enabled: bool = False
    # Seconds after a profile first changes before it is written to Oracle.
    # Worst case to Oracle: delay + interval (+ write time).
    summary_hybrid_persist_delay_s: int = 360
    # How often the background writer looks for due profiles.
    summary_hybrid_persist_interval_s: int = 60
    summary_hybrid_persist_batch_size: int = 50
    # Attempts to apply one update when other updates keep racing it.
    summary_hybrid_commit_retries: int = 5
    # Per-profile writer lock. Oracle writes are fenced, so an expired lock
    # cannot let an older copy overwrite a newer one.
    summary_hybrid_lock_ttl_s: int = 120
    # Upper bound for writing pending profiles at shutdown or startup.
    summary_hybrid_flush_timeout_s: int = 120
    # While the hybrid store is off, write leftover pending profiles to
    # Oracle at startup (see the rollback notes in summary_store.py).
    summary_hybrid_drain_on_disable: bool = True

    # Hybrid conversation-summary storage (conversation_summary_store.py):
    # Redis holds each user's latest conversation summaries, Oracle
    # EM_EPISODIC_SUMMARIES is the durable copy written in the background.
    # Off by default. Lock TTL, commit retries, batch size, flush timeout and
    # drain-on-disable are shared with the summary_hybrid_* settings above.
    conversation_summary_hybrid_enabled: bool = True
    # Summaries kept per user (rolling window by conversation activity).
    conversation_summary_cache_limit: int = 20
    # TTL of persisted cached summaries; unpersisted ones never expire.
    conversation_summary_cache_ttl_s: int = 86400
    # Redis -> Oracle: written within delay + interval (+ write time).
    conversation_summary_hybrid_persist_delay_s: int = 15
    conversation_summary_hybrid_persist_interval_s: int = 10
    # Characters of conversation summaries per prompt (current conversation
    # plus selected previous ones); 12000 matches the earlier 3 x 4000 cap.
    conversation_summary_context_max_chars: int = 12000

    # Chat history kept in Redis for the UI (redis_store.py): seconds after
    # a conversation's last save before its messages and sidebar entry
    # expire (conv:*, user_convs:*), and the same for the per-session agent
    # history (session_history:*). Each save restarts the clock. The memory
    # copy of every turn in Oracle EM_MESSAGE_EMBEDDINGS does not expire.
    # The env vars override these, also live from llm.env (max 30 days).
    redis_conversation_ttl_s: int = 864000
    redis_session_ttl_s: int = 86400

    # Past-conversation search (raw_turn_store.py): the model can search the
    # user's own earlier messages by keyword when the memory summaries do not
    # answer a question (tool search_past_conversations). The backend copies
    # each turn to Redis (memturns:*, expiring like the chat history above)
    # and Oracle; the current conversation is searched first, then older
    # ones, Redis before Oracle. Needs a verified identity (profile access).
    raw_turn_search_enabled: bool = True
    raw_turn_search_max_turns: int = 5        # turns returned per search
    raw_turn_search_max_chars: int = 3000     # text returned per search
    raw_turn_redis_max_turns: int = 500       # turns kept per conversation

    # Earlier conversations need the user's consent (past_context.py): a turn
    # gets no summaries of earlier conversations and no past-conversation
    # search unless the backend found one that would help, asked the user,
    # and the user agreed. Off: earlier conversations are never offered.
    past_context_offer_enabled: bool = True
    # Keyword prefilter before the model judges relevance: share of the
    # message's words found in a summary (0..1). Higher = fewer judge calls.
    past_context_min_keyword_score: float = 0.2
    past_context_max_candidates: int = 5      # summaries shown to the judge
    past_context_offer_ttl_s: int = 86400     # an unanswered offer expires
    past_context_choice_ttl_s: int = 2592000  # agreed/refused, per conversation
    # One consent per conversation (conversation_consent.py), replacing the
    # per-offer consent above: profile and current chat first, one question at
    # most, then on/off until the user says otherwise; earlier chats are found
    # by meaning. Needs past_context_offer_enabled.
    past_context_conversation_consent_enabled: bool = True
    # Similarity (cosine, bge-m3) for an earlier chat to be considered / to be
    # worth the one question (the model must then also pick it).
    past_context_min_similarity: float = 0.45
    past_context_ask_similarity: float = 0.50
    # Raw messages of the chosen chats added next to their summaries, closest
    # to the question first (characters for all chats together).
    past_context_detail_max_chars: int = 8000

    # Skip episodic extraction for turns whose "analysis" may be fabricated:
    # files attached but no content-reading tool actually ran, or the
    # agent's own confidence score is too low to trust.
    memory_gate_unanalyzed_attachments: bool = True
    memory_min_confidence_to_summarize: float = 0.6  # 0 disables this check

    # Conversation-level consolidation (collapses per-turn summaries into one
    # summary once a conversation goes idle)
    memory_consolidation_enabled: bool = True
    # A conversation is summarized once idle this long; worst case to
    # EM_CONVERSATION_SUMMARY: idle + sweep interval + one model call.
    memory_conversation_idle_s: int = 300
    memory_consolidation_sweep_interval_s: int = 10
    # Retry backoff (doubling, max 900s) for a conversation whose
    # consolidation did not complete; a new turn resets it.
    memory_consolidation_retry_s: int = 120
    memory_consolidation_max_chars: int = 120000
    # The stored conversation summary is updated with the turns added since
    # it was written, one chunk of turns per model call, so every request
    # fits the model's context window (a local model with a 4096-token
    # window silently drops the start of a longer prompt).
    memory_consolidation_chunk_chars: int = 5000
    # Upper bound for one conversation summary. The model sees only its
    # latest part when adding to it, and shortens it piece by piece once it
    # is over (memory_manager.py), so it can exceed the model's context.
    memory_conversation_summary_max_chars: int = 20000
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

    # Oracle outages (oracle_retry_queue.py): how often MemoryManager tries
    # to create the Oracle pool when startup could not, and runs the writes
    # that failed while Oracle was unavailable (turn messages, and profile
    # updates when the hybrid profile store is off). A failed write is
    # retried after the base delay, doubling up to the maximum, until it
    # succeeds; queued writes are kept in Redis and never expire.
    oracle_recovery_interval_s: int = 30
    oracle_retry_base_s: int = 30
    oracle_retry_max_s: int = 900
    oracle_retry_batch_size: int = 100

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
        self.memory_recent_summary_limit = int(
            os.environ.get(
                "MEMORY_RECENT_SUMMARY_LIMIT", str(self.memory_recent_summary_limit)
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
        self.summary_hybrid_enabled = self._bool_env(
            "SUMMARY_HYBRID_ENABLED", default=self.summary_hybrid_enabled
        )
        for attr, env_name in (
            ("summary_hybrid_persist_delay_s", "SUMMARY_HYBRID_PERSIST_DELAY_S"),
            ("summary_hybrid_persist_interval_s", "SUMMARY_HYBRID_PERSIST_INTERVAL_S"),
            ("summary_hybrid_persist_batch_size", "SUMMARY_HYBRID_PERSIST_BATCH_SIZE"),
            ("summary_hybrid_commit_retries", "SUMMARY_HYBRID_COMMIT_RETRIES"),
            ("summary_hybrid_lock_ttl_s", "SUMMARY_HYBRID_LOCK_TTL_S"),
            ("summary_hybrid_flush_timeout_s", "SUMMARY_HYBRID_FLUSH_TIMEOUT_S"),
        ):
            setattr(self, attr, int(os.environ.get(env_name, str(getattr(self, attr)))))
        self.summary_hybrid_drain_on_disable = self._bool_env(
            "SUMMARY_HYBRID_DRAIN_ON_DISABLE",
            default=self.summary_hybrid_drain_on_disable,
        )
        self.conversation_summary_hybrid_enabled = self._bool_env(
            "CONVERSATION_SUMMARY_HYBRID_ENABLED",
            default=self.conversation_summary_hybrid_enabled,
        )
        for attr, env_name in (
            ("conversation_summary_cache_limit", "CONVERSATION_SUMMARY_CACHE_LIMIT"),
            ("conversation_summary_cache_ttl_s", "CONVERSATION_SUMMARY_CACHE_TTL_S"),
            ("conversation_summary_hybrid_persist_delay_s", "CONVERSATION_SUMMARY_HYBRID_PERSIST_DELAY_S"),
            ("conversation_summary_hybrid_persist_interval_s", "CONVERSATION_SUMMARY_HYBRID_PERSIST_INTERVAL_S"),
            ("conversation_summary_context_max_chars", "CONVERSATION_SUMMARY_CONTEXT_MAX_CHARS"),
            ("redis_conversation_ttl_s", "APEX_REDIS_CONV_TTL"),
            ("redis_session_ttl_s", "APEX_REDIS_SESSION_TTL"),
        ):
            setattr(self, attr, int(os.environ.get(env_name, str(getattr(self, attr)))))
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
        self.memory_consolidation_retry_s = int(
            os.environ.get(
                "MEMORY_CONSOLIDATION_RETRY_S", str(self.memory_consolidation_retry_s)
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
        self.memory_consolidation_chunk_chars = int(
            os.environ.get(
                "MEMORY_CONSOLIDATION_CHUNK_CHARS",
                str(self.memory_consolidation_chunk_chars),
            )
        )
        self.memory_conversation_summary_max_chars = int(
            os.environ.get(
                "MEMORY_CONVERSATION_SUMMARY_MAX_CHARS",
                str(self.memory_conversation_summary_max_chars),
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
        self.raw_turn_search_enabled = self._bool_env(
            "RAW_TURN_SEARCH_ENABLED", default=self.raw_turn_search_enabled
        )
        for attr, env_name in (
            ("raw_turn_search_max_turns", "RAW_TURN_SEARCH_MAX_TURNS"),
            ("raw_turn_search_max_chars", "RAW_TURN_SEARCH_MAX_CHARS"),
            ("raw_turn_redis_max_turns", "RAW_TURN_REDIS_MAX_TURNS"),
            ("past_context_max_candidates", "PAST_CONTEXT_MAX_CANDIDATES"),
            ("past_context_detail_max_chars", "PAST_CONTEXT_DETAIL_MAX_CHARS"),
            ("past_context_offer_ttl_s", "PAST_CONTEXT_OFFER_TTL_S"),
            ("past_context_choice_ttl_s", "PAST_CONTEXT_CHOICE_TTL_S"),
            ("oracle_recovery_interval_s", "ORACLE_RECOVERY_INTERVAL_S"),
            ("oracle_retry_base_s", "ORACLE_RETRY_BASE_S"),
            ("oracle_retry_max_s", "ORACLE_RETRY_MAX_S"),
            ("oracle_retry_batch_size", "ORACLE_RETRY_BATCH_SIZE"),
        ):
            setattr(self, attr, int(os.environ.get(env_name, str(getattr(self, attr)))))
        self.past_context_offer_enabled = self._bool_env(
            "PAST_CONTEXT_OFFER_ENABLED", default=self.past_context_offer_enabled
        )
        self.past_context_conversation_consent_enabled = self._bool_env(
            "PAST_CONTEXT_CONVERSATION_CONSENT_ENABLED",
            default=self.past_context_conversation_consent_enabled,
        )
        for attr, env_name in (
            ("past_context_min_similarity", "PAST_CONTEXT_MIN_SIMILARITY"),
            ("past_context_ask_similarity", "PAST_CONTEXT_ASK_SIMILARITY"),
        ):
            setattr(self, attr, float(os.environ.get(env_name, str(getattr(self, attr)))))
        self.past_context_min_keyword_score = float(
            os.environ.get(
                "PAST_CONTEXT_MIN_KEYWORD_SCORE",
                str(self.past_context_min_keyword_score),
            )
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


def profile_smart_update_enabled() -> bool:
    """PROFILE_SMART_UPDATE_ENABLED, default off, read at call time.

    On: memory/profile_update decides how profile facts are saved.
    """
    return EpisodicMemoryConfig._bool_env("PROFILE_SMART_UPDATE_ENABLED", default=False)


def reliable_recall_enabled() -> bool:
    """PAST_CONTEXT_RELIABLE_RECALL_ENABLED, default off, read at call time.

    On: memory/recall finds the earlier chat that holds the answer. Needs
    PAST_CONTEXT_CONVERSATION_CONSENT_ENABLED.
    """
    return EpisodicMemoryConfig._bool_env("PAST_CONTEXT_RELIABLE_RECALL_ENABLED", default=False)
