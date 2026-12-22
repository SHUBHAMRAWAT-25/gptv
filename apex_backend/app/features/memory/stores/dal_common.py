"""Shared pieces of the Oracle DAL: MemoryEntry, OracleDALError and small row helpers.

Moved out of dal.py unchanged; dal.py re-imports every name here.
"""

import logging
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
import oracledb


# Same logger as dal.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.stores.dal")


_FACT_KEY_CLEAN = re.compile(r"[^a-z0-9_]+")


def _init_oracledb_thick_mode() -> None:
    """Initialize oracledb in thick mode to support national character sets.
    
    This is required when the Oracle database uses national character sets
    (like AL16UTF16) that are not supported in thin mode.
    
    Note: If Oracle Instant Client is not installed, this will fail gracefully
    and the application will continue to run in thin mode (which is the default
    mode for oracledb and supports most use cases).
    """
    import io
    import contextlib
    
    try:
        # Check if already initialized (thick mode can only be initialized once)
        if hasattr(oracledb, 'thick_mode_initialized'):
            return
        
        # Suppress stderr during initialization to prevent Oracle client error
        # messages from triggering UnicodeDecodeError in the redirector
        stderr_capture = io.StringIO()
        with contextlib.redirect_stderr(stderr_capture):
            # Initialize in thick mode with default Oracle Instant Client location
            # The library will look for instantclient in standard locations
            oracledb.init_oracle_client()
        
        oracledb.thick_mode_initialized = True
        logger.info("oracledb initialized in thick mode for national character set support")
    except Exception as e:
        # If initialization fails, log at INFO level (not WARNING) because
        # thin mode is the expected fallback when Oracle Instant Client is not installed.
        # Only log as WARNING if the user explicitly configured Oracle but the client
        # library is missing - this is a configuration issue, not an error.
        logger.info(f"oracledb thick mode not available (Oracle Instant Client not installed), continuing in thin mode: {e}")
        oracledb.thick_mode_initialized = False


def _persona_facts_from_summary_row(
    summary_data: Dict[str, Any],
) -> List[Dict[str, str]]:
    """Turn one EM_USER_SUMMARY JSON object into chat persona facts.

    Preserve summary fields as written instead of inferring identities or roles.
    """
    def category_for(path: str) -> str:
        root = path.split(".", 1)[0]
        if root == "profile" or root.startswith("profile_"):
            return "personal_details"
        if root == "technical_skills" or root.startswith("technical_skills_"):
            return "tech_stack"
        if root in {"technical_preferences", "response_preferences"} or root.startswith(
            ("technical_preferences_", "response_preferences_")
        ):
            return "preferences"
        if root in {"current_projects", "previous_projects"} or root.startswith(
            ("current_projects_", "previous_projects_")
        ):
            return "projects"
        if root == "professional_experience" or root.startswith("professional_experience_"):
            return "expertise_areas"
        if root == "team_structure" or root.startswith("team_structure_"):
            return "work_contacts"
        return "other"

    def flatten(value: Any, path: str) -> List[Dict[str, str]]:
        if value is None or value == "":
            return []
        if isinstance(value, dict):
            facts: List[Dict[str, str]] = []
            for key, nested in value.items():
                nested_path = f"{path}.{key}" if path else str(key)
                facts.extend(flatten(nested, nested_path))
            return facts
        if isinstance(value, list):
            if not value:
                return []
            if all(not isinstance(item, (dict, list)) for item in value):
                text = ", ".join(str(item) for item in value if item not in (None, ""))
                return ([{
                    "key": path.replace(".", "_"),
                    "value": text,
                    "category": category_for(path),
                }] if text else [])
            facts = []
            for index, item in enumerate(value):
                facts.extend(flatten(item, f"{path}_{index}"))
            return facts
        text = str(value).strip()
        if not text:
            return []
        return [{
            "key": _FACT_KEY_CLEAN.sub("_", path.lower()).strip("_"),
            "value": text,
            "category": category_for(path),
        }]

    return flatten(summary_data, "")


@dataclass
class MemoryEntry:
    """Represents a single memory entry in the database."""

    message_id: str
    conversation_id: str
    login_id: str
    role: str
    content: str
    embedding_text: Optional[str] = None
    content_hash: Optional[str] = None
    model_name: Optional[str] = None
    embedding_dim: Optional[int] = None
    sequence_no: int = 0
    timestamp_ms: Optional[int] = None
    created_at: Optional[Any] = None
    updated_at: Optional[Any] = None
    memory_type: str = "turn"

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "message_id": self.message_id,
            "conversation_id": self.conversation_id,
            "login_id": self.login_id,
            "role": self.role,
            "content": self.content,
            "embedding_text": self.embedding_text,
            "content_hash": self.content_hash,
            "model_name": self.model_name,
            "embedding_dim": self.embedding_dim,
            "sequence_no": self.sequence_no,
            "timestamp_ms": self.timestamp_ms,
            "created_at": str(self.created_at) if self.created_at else None,
            "updated_at": str(self.updated_at) if self.updated_at else None,
            "memory_type": self.memory_type,
        }


class OracleDALError(Exception):
    """Raised when Oracle database operations fail."""

    pass


def _read_db_text(value: Any) -> str:
    """Convert an oracle VARCHAR/CLOB value to text"""
    if value is None:
        return ""

    #Oracle CLOB/LOB
    if hasattr(value, "read"):
        value = value.read()

    if isinstance(value, bytes):
        return value.decode("utf-8", errors= "replace")

    return str(value)


def _read_summary_json(value: Any) -> Optional[Dict[str, Any]]:
    """Decode Oracle native JSON, CLOB or JSON text without hiding read errors.

    Only SQL NULL represents an absent profile. Malformed JSON and valid
    JSON of a different shape must not be used as an empty profile.
    """
    if value is None:
        return None
    if hasattr(value, "read"):
        value = value.read()
    data = value if isinstance(value, dict) else json.loads(value)
    if not isinstance(data, dict):
        raise OracleDALError("SUMMARY_JSON must contain a JSON object")
    return data
