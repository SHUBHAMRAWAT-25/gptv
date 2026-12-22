"""Per-session FileStore and conversation history management.

History is kept in-memory for fast agent access AND synced to Redis
for persistence across server restarts.
"""

import threading
import time
from typing import Dict, List, Tuple

from app.features.chat.tools import FileStore


class SessionState:
    __slots__ = ("store", "conversation_history", "created_at", "lock", "last_ppt_outline", "tool_result_cache", "ppt_session")

    def __init__(self):
        self.store = FileStore()
        self.conversation_history: List[Dict[str, str]] = []
        self.created_at = time.time()
        self.lock = threading.Lock()
        self.last_ppt_outline = None
        # Cross-turn cache for read-only tool results (PDF reads, Excel reads, etc.).
        # Keyed by a stable hash of (tool_name, args, file fingerprint).
        # Cache is invalidated whenever a new file is uploaded to the session.
        self.tool_result_cache: Dict[str, str] = {}
        # Thread-scoped presentation session state
        self.ppt_session = None


class SessionManager:
    """Thread-safe, in-memory session store keyed by (login_id, session_id).

    On first access, tries to restore conversation_history from Redis.
    After each mutation, syncs history back to Redis.
    """

    def __init__(self):
        self._sessions: Dict[Tuple[str, str], SessionState] = {}
        self._global_lock = threading.Lock()

    def get_or_create(self, login_id: str, session_id: str, temporary_chat: bool = False) -> SessionState:
        key = (login_id, session_id)
        if key not in self._sessions:
            with self._global_lock:
                if key not in self._sessions:
                    session = SessionState()
                    # Try to restore history from Redis, but clear it for temporary chats
                    try:
                        from . import redis_store
                        cached = redis_store.load_session_history(login_id, session_id)
                        if cached and not temporary_chat:
                            session.conversation_history = cached
                        elif temporary_chat:
                            # For temporary chats, start with empty history to prevent
                            # persona information from previous conversations from being used
                            session.conversation_history = []
                        session.last_ppt_outline = redis_store.load_session_outline(
                            login_id, session_id
                        )
                        if session.last_ppt_outline:
                            try:
                                setattr(session.store, "_last_ppt_outline", session.last_ppt_outline)
                            except Exception:
                                pass
                    except Exception:
                        pass  # Redis unavailable — start fresh
                    self._sessions[key] = session
        return self._sessions[key]

    def get_store(self, login_id: str, session_id: str) -> FileStore:
        return self.get_or_create(login_id, session_id).store

    def get_history(self, login_id: str, session_id: str) -> List[Dict[str, str]]:
        return self.get_or_create(login_id, session_id).conversation_history

    def append_history(self, login_id: str, session_id: str, role: str, content: str, temporary_chat: bool = False):
        session = self.get_or_create(login_id, session_id)
        session.conversation_history.append({"role": role, "content": content})
        self._sync_to_redis(login_id, session_id, session, temporary_chat)

    def set_history(self, login_id: str, session_id: str, history: List[Dict[str, str]], temporary_chat: bool = False):
        """Replace the entire history (e.g. when loading a conversation)."""
        session = self.get_or_create(login_id, session_id)
        session.conversation_history = list(history)
        self._sync_to_redis(login_id, session_id, session, temporary_chat)

    def clear_history(self, login_id: str, session_id: str):
        session = self.get_or_create(login_id, session_id)
        session.conversation_history.clear()
        try:
            from . import redis_store
            redis_store.clear_session_history(login_id, session_id)
            redis_store.clear_session_outline(login_id, session_id)
        except Exception:
            pass

    def cleanup_stale(self, max_age_hours: float = 24.0):
        cutoff = time.time() - max_age_hours * 3600
        with self._global_lock:
            stale = [k for k, v in self._sessions.items() if v.created_at < cutoff]
            for k in stale:
                del self._sessions[k]

    def _sync_to_redis(self, login_id: str, session_id: str, session: SessionState, temporary_chat: bool = False):
        """Best-effort sync of history to Redis."""
        try:
            from . import redis_store
            # Skip sync if temporary chat mode is enabled (either globally or per-request)
            if not (temporary_chat or redis_store.is_temporary_chat_mode()):
                session.last_ppt_outline = getattr(session.store, "_last_ppt_outline", None)
                redis_store.save_session_history(
                    login_id, session_id, session.conversation_history
                )
                redis_store.save_session_outline(
                    login_id, session_id, session.last_ppt_outline
                )
        except Exception:
            pass  # Redis unavailable — memory-only mode

    def invalidate_tool_cache(self, login_id: str, session_id: str) -> None:
        """Clear the cross-turn tool result cache.

        Must be called whenever a new file is uploaded to the session so that
        subsequent agent turns re-read the updated store instead of returning
        stale results from the previous file set.
        """
        key = (login_id, session_id)
        if key in self._sessions:
            self._sessions[key].tool_result_cache.clear()

    def get_tool_cache(self, login_id: str, session_id: str) -> Dict[str, str]:
        """Return the live tool result cache dict for this session.

        The caller should hold a reference to this dict (not copy it) so that
        writes to the per-request alias automatically update the session cache.
        """
        return self.get_or_create(login_id, session_id).tool_result_cache


# Singleton
session_manager = SessionManager()
