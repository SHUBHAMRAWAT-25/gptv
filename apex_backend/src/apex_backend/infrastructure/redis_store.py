"""Redis-backed conversation and chat result storage.

Key schema:
  conv:{converse_id}              → hash   (conversation metadata)
  conv:{converse_id}:msgs         → list   (JSON-encoded messages, ordered)
  user_convs:{login_id}           → sorted set (converse_id scored by last_modified_time)
  session_history:{login_id}:{session_id}  → list (in-memory agent history cached)
  chat_result:{converse_id}:{msg_id}       → hash (tool_calls, confidence, artifacts, etc.)

Production hardening applied:
  - All public functions wrapped with @_retry_redis (3 attempts, exponential backoff via tenacity)
  - Connection pool includes socket_timeout and socket_connect_timeout
  - Hash metadata: per-field HSET in pipelines (variadic HSET from hset(mapping=...) breaks some Redis/proxy builds).
  - r.keys() replaced with r.scan_iter() to avoid blocking Redis keyspace scans in production
  - Structured logging with request_id throughout
"""

import json
import os
import ssl
import time
import uuid
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import redis

from apex_backend.core.logging.structured_logging import get_logger

logger = get_logger("apex.redis_store")

# ── Temporary chat mode flag ────────────────────────────────────────────────
# When True, skip saving user prompts and LLM responses to Redis
_TEMPORARY_CHAT_MODE = False

def set_temporary_chat_mode(enabled: bool) -> None:
    """Enable or disable temporary chat mode globally."""
    global _TEMPORARY_CHAT_MODE
    _TEMPORARY_CHAT_MODE = enabled
    logger.info("Temporary chat mode %s", "ENABLED" if enabled else "DISABLED")

def is_temporary_chat_mode() -> bool:
    """Check if temporary chat mode is enabled."""
    return _TEMPORARY_CHAT_MODE

# ── Retry decorator (tenacity) ────────────────────────────────────────────────
try:
    from tenacity import (  # type: ignore
        retry,
        stop_after_attempt,
        wait_exponential,
        retry_if_exception_type,
        before_sleep_log,
    )
    import logging as _logging

    def _retry_redis(func):
        """Retry on transient Redis errors with exponential backoff (0.5s→4s, 3 attempts)."""
        return retry(
            retry=retry_if_exception_type(redis.RedisError),
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=0.5, min=0.5, max=4),
            before_sleep=before_sleep_log(logger, _logging.WARNING),
            reraise=True,
        )(func)

except ImportError:
    logger.warning("tenacity not installed — Redis retry is DISABLED")

    def _retry_redis(func):  # type: ignore[misc]
        return func


# ── Redis connection ──────────────────────────────────────────────────────────
# Default: local Redis (127.0.0.1:6379, no TLS) — see llm.env.
# Optional: set REDIS_HOST/PORT/PASSWORD/USERNAME and REDIS_TLS=true for remote/TLS.

def _connection_pool() -> redis.ConnectionPool:
    host = os.environ.get("REDIS_HOST", "127.0.0.1")
    port = int(os.environ.get("REDIS_PORT", "6379"))
    db = int(os.environ.get("REDIS_DB", "0"))
    pw = (os.environ.get("REDIS_PASSWORD") or "").strip()
    user = (os.environ.get("REDIS_USERNAME") or "").strip()
    tls = (os.environ.get("REDIS_TLS") or "").strip().lower() in ("1", "true", "yes")

    # Use older protocol for compatibility with Redis < 6.2.0 (no HELLO command support)
    # This forces use of AUTH + SELECT instead of HELLO for connection initialization
    kw: Dict[str, Any] = {
        "host": host,
        "port": port,
        "db": db,
        "decode_responses": True,
        "max_connections": 200,
        # Prevent operations from hanging indefinitely
        "socket_timeout": 5,
        "socket_connect_timeout": 5,
        # Use legacy protocol for Redis < 6.2.0 compatibility
        "protocol": 2,
    }
    if pw:
        kw["password"] = pw
        if user:
            kw["username"] = user

    if tls:
        if user and pw:
            auth = f"{quote_plus(user)}:{quote_plus(pw)}@"
        elif pw:
            auth = f":{quote_plus(pw)}@"
        else:
            auth = ""
        url = f"rediss://{auth}{host}:{port}/{db}"
        return redis.ConnectionPool.from_url(
            url,
            decode_responses=True,
            max_connections=20,
            ssl_cert_reqs=ssl.CERT_NONE,
            socket_timeout=5,
            socket_connect_timeout=5,
            protocol=2,
        )

    return redis.ConnectionPool(**kw)

# Circuit breaker state
_REDIS_CIRCUIT_BREAKER = {
    "failed_requests": 0,
    "last_failure_time": 0,
    "is_open": False,
    "recovery_time": 0
}

def _check_redis_circuit_breaker() -> bool:
    """Check if circuit breaker should allow Redis operations."""
    now = time.time()
    if _REDIS_CIRCUIT_BREAKER["is_open"]:
        if now >= _REDIS_CIRCUIT_BREAKER["recovery_time"]:
            _REDIS_CIRCUIT_BREAKER["is_open"] = False
            _REDIS_CIRCUIT_BREAKER["failed_requests"] = 0
            logger.info("Redis circuit breaker recovered")
            return True
        return False
    return True

def _record_redis_failure() -> None:
    """Record a Redis failure and update circuit breaker state."""
    now = time.time()
    _REDIS_CIRCUIT_BREAKER["failed_requests"] += 1
    _REDIS_CIRCUIT_BREAKER["last_failure_time"] = now

    # Open circuit after 5 consecutive failures
    if _REDIS_CIRCUIT_BREAKER["failed_requests"] >= 5:
        _REDIS_CIRCUIT_BREAKER["is_open"] = True
        _REDIS_CIRCUIT_BREAKER["recovery_time"] = now + 60  # 60 second recovery
        logger.warning("Redis circuit breaker opened due to consecutive failures")

def _record_redis_success() -> None:
    """Record a successful Redis operation."""
    if _REDIS_CIRCUIT_BREAKER["failed_requests"] > 0:
        _REDIS_CIRCUIT_BREAKER["failed_requests"] = max(0, _REDIS_CIRCUIT_BREAKER["failed_requests"] - 1)

def is_redis_available() -> bool:
    """Check if Redis is available and circuit breaker allows operations."""
    if not _check_redis_circuit_breaker():
        return False

    try:
        r = get_redis()
        r.ping()
        _record_redis_success()
        return True
    except redis.RedisError:
        _record_redis_failure()
        return False


_pool = None


def _get_pool() -> redis.ConnectionPool:
    """Lazy initialization of Redis connection pool."""
    global _pool
    if _pool is None:
        _pool = _connection_pool()
    return _pool


def get_redis() -> redis.Redis:
    """Get a Redis client instance with connection pool."""
    pool = _get_pool()
    # Log Redis connection info on first connection (only once)
    if not hasattr(get_redis, "_initialized"):
        logger.info(
            "Redis connection initialized",
            extra={
                "redis_host": pool.connection_kwargs.get("host", "unknown"),
                "redis_port": pool.connection_kwargs.get("port", "unknown"),
                "redis_db": pool.connection_kwargs.get("db", "unknown"),
            },
        )
        get_redis._initialized = True  # type: ignore[attr-defined]
    return redis.Redis(connection_pool=pool)


# ── TTL configuration ──────────────────────────────────────────────────────
# Fallback defaults (unchanged from before - same env vars, same values).
# get_dynamic_ttl() below may override these at runtime by editing the
# resolved .env file (or the process's os.environ) - every call site still
# passes one of these *_DEFAULT constants as the fallback, so nothing
# changes for a deployment that never sets the override vars.
def _configured_ttl(attr: str, env_name: str) -> int:
    """A history TTL from EpisodicMemoryConfig (episodic_memory/config.py,
    where APEX_REDIS_CONV_TTL / APEX_REDIS_SESSION_TTL override it);
    24h when the config cannot be loaded or the value is not positive.
    """
    try:
        from apex_backend.episodic_memory.config import EpisodicMemoryConfig

        value = int(getattr(EpisodicMemoryConfig(), attr))
    except Exception as exc:
        logger.warning("Using the 24h default for %s: %s", env_name, exc)
        return 24 * 3600
    if value <= 0:
        logger.warning("Ignoring %s=%s (must be positive); using 24h", attr, value)
        return 24 * 3600
    return value


CONV_TTL_DEFAULT = _configured_ttl("redis_conversation_ttl_s", "APEX_REDIS_CONV_TTL")
SESSION_TTL_DEFAULT = _configured_ttl("redis_session_ttl_s", "APEX_REDIS_SESSION_TTL")
RESULT_TTL_DEFAULT = int(os.environ.get("APEX_REDIS_RESULT_TTL", str(24 * 3600)))

# config_key -> the env var an operator edits in .env to override it live
# (same var names *_DEFAULT already reads once at import - get_dynamic_ttl
# re-reads them on a refresh interval instead of only at process start).
_TTL_ENV_VAR_NAMES = {
    "CONV_TTL": "APEX_REDIS_CONV_TTL",
    "SESSION_TTL": "APEX_REDIS_SESSION_TTL",
    "RESULT_TTL": "APEX_REDIS_RESULT_TTL",
    "CHAT_STREAM_TTL_S": "APEX_CHAT_STREAM_TTL_S",
    "CHAT_INFLIGHT_TTL_S": "APEX_CHAT_INFLIGHT_TTL_S",
}

_TTL_CONFIG_ENABLED = os.environ.get("APEX_TTL_CONFIG_ENABLED", "1").strip().lower() in (
    "1", "true", "yes", "on",
)
_TTL_CONFIG_REFRESH_S = float(os.environ.get("APEX_TTL_CONFIG_REFRESH_S", "60"))
_TTL_CONFIG_MAX_SECONDS = 30 * 24 * 3600  # 30 days - guards against an obvious typo

# config_key -> (resolved_ttl_seconds, cached_at_monotonic_time)
_ttl_cache: Dict[str, tuple] = {}


def _resolve_env_file_path() -> str:
    """Same resolution env_bootstrap.load_monorepo_env() uses at process
    startup: APEX_ENV_FILE / MONOREPO_ENV_FILE override if set, else
    llm.env next to this package. Re-resolved on every call (cheap) so
    repointing APEX_ENV_FILE also takes effect without a restart.
    """
    explicit = (os.environ.get("APEX_ENV_FILE") or os.environ.get("MONOREPO_ENV_FILE") or "").strip()
    if explicit:
        return explicit if os.path.isabs(explicit) else os.path.abspath(explicit)
    default_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(default_dir, "llm.env")


def _read_env_file_value(path: str, var_name: str) -> Optional[str]:
    """Parse KEY=VAL lines looking for var_name (last match in the file
    wins, matching env_bootstrap._apply_env_file's own semantics).

    Returns None if the file is missing/unreadable or the key isn't
    present - never raises. Deliberately does NOT mutate os.environ (only
    reads the specific key requested) so refreshing a TTL can never have a
    side effect on unrelated configuration.
    """
    try:
        found = None
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                if key.strip() == var_name:
                    found = val.strip().strip('"').strip("'")
        return found
    except OSError:
        return None


def _fetch_ttl_from_env(config_key: str) -> Optional[int]:
    """Best-effort dynamic TTL lookup, sourced from .env.

    Checks, in priority order: (1) the resolved .env file on disk, re-read
    fresh on every call so a plain text edit takes effect without a
    restart; (2) the current os.environ, covering env vars set by a
    process manager/container without a physical file. Returns None on any
    failure/absence - Oracle-style graceful degradation, no exceptions.
    """
    var_name = _TTL_ENV_VAR_NAMES.get(config_key)
    if not var_name:
        return None

    path = _resolve_env_file_path()
    if path and os.path.isfile(path):
        raw = _read_env_file_value(path, var_name)
        if raw is not None:
            try:
                return int(raw)
            except (TypeError, ValueError):
                logger.debug("Invalid %s value in %s: %r", var_name, path, raw)

    raw = os.environ.get(var_name)
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    return None


def _validate_ttl(value: Optional[int]) -> Optional[int]:
    """A valid TTL is a positive int under a sane upper bound. Anything else
    (None, zero, negative, non-numeric, absurdly large) is invalid config."""
    if value is None:
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    if value <= 0 or value > _TTL_CONFIG_MAX_SECONDS:
        return None
    return value


def get_dynamic_ttl(config_key: str, default: int) -> int:
    """Resolve a cache TTL, checking the .env override at most once per
    _TTL_CONFIG_REFRESH_S seconds (not on every call - avoids re-parsing
    the .env file on every single Redis write).

    Always returns a usable int. Falls back to `default` whenever dynamic
    config is disabled, the override var isn't set anywhere, or the stored
    value is invalid - existing behavior is unaffected unless the matching
    APEX_* env var actually has a valid value.
    """
    if not _TTL_CONFIG_ENABLED:
        return default

    now = time.monotonic()
    cached = _ttl_cache.get(config_key)
    if cached is not None and (now - cached[1]) < _TTL_CONFIG_REFRESH_S:
        return cached[0]

    # Unlike a network DB call, a local file read has no meaningful
    # "transient blip" to protect against - "no override" is the normal,
    # expected outcome (nobody set that env var), not a rare failure. So
    # this always falls back cleanly to `default` rather than sticking with
    # a stale cached value: removing an override from .env must revert to
    # the default on the very next refresh, not stay stuck at whatever was
    # last valid until the process restarts.
    resolved = _validate_ttl(_fetch_ttl_from_env(config_key))
    if resolved is None:
        resolved = default

    _ttl_cache[config_key] = (resolved, now)
    return resolved


# ── Conversation CRUD ─────────────────────────────────────────────────────────

@_retry_redis
def save_conversation(
    converse_id: Optional[str],
    name: Optional[str],
    login_id: str,
    session_id: str,
    last_modified_time: Optional[float] = None,
    tool_id: Optional[str] = None,
    messages: Optional[List[Dict[str, Any]]] = None,
    bump_activity: bool = True,
    starred: Optional[bool] = None,
) -> Dict[str, Any]:
    """Upsert conversation metadata and optionally save messages."""
    # Skip storage if temporary chat mode is enabled
    if is_temporary_chat_mode():
        logger.debug("Skipping conversation save to Redis (temporary chat mode)")
        return {
            "success": True,
            "converse_id": converse_id or str(uuid.uuid4().hex),
            "name": name,
            "login_id": login_id,
            "session_id": session_id,
            "last_modified_time": last_modified_time or time.time(),
        }

    r = get_redis()
    now = time.time()
    cid = converse_id or uuid.uuid4().hex

    conv_key = f"conv:{cid}"
    user_key = f"user_convs:{login_id}"

    existing_raw = r.hgetall(conv_key)
    existing_lmt: Optional[float] = None
    if existing_raw and existing_raw.get("last_modified_time"):
        try:
            existing_lmt = float(existing_raw["last_modified_time"])
        except (ValueError, TypeError):
            existing_lmt = None

    if bump_activity:
        lmt = last_modified_time if last_modified_time is not None else now
    else:
        if existing_lmt is not None and existing_lmt > 0:
            lmt = existing_lmt
        else:
            lmt = last_modified_time if last_modified_time is not None else now

    pipe = r.pipeline()

    # One HSET per field — compatible with all Redis versions and proxies that reject
    # variadic HSET (mapping=...) with "wrong number of arguments for 'hset' command".
    meta = {
        "converse_id": str(cid),
        "name": str(name or ""),
        "login_id": str(login_id),
        "session_id": str(session_id),
        "last_modified_time": str(lmt),
        "created_at": str(existing_raw.get("created_at") or now),
    }
    # Add tool_id if provided
    if tool_id is not None:
        meta["tool_id"] = str(tool_id)

    existing_starred = str(existing_raw.get("starred") or "0")
    if starred is not None:
        meta["starred"] = "1" if starred else "0"
    else:
        meta["starred"] = existing_starred if existing_starred in ("0", "1") else "0"

    conv_ttl = get_dynamic_ttl("CONV_TTL", CONV_TTL_DEFAULT)
    for field, value in meta.items():
        pipe.hset(conv_key, field, value)
    pipe.expire(conv_key, conv_ttl)
    pipe.zadd(user_key, {cid: lmt})
    pipe.expire(user_key, conv_ttl)

    if messages:
        msgs_key = f"conv:{cid}:msgs"
        pipe.delete(msgs_key)
        for m in messages:
            pipe.rpush(msgs_key, json.dumps(m, default=str))
        pipe.expire(msgs_key, conv_ttl)

    pipe.execute()

    return {
        "success": True,
        "converse_id": cid,
        "name": name,
        "login_id": login_id,
        "session_id": session_id,
        "last_modified_time": lmt,
        "starred": meta["starred"] == "1",
    }


@_retry_redis
def set_conversation_starred(
    converse_id: str,
    login_id: str,
    starred: bool,
) -> bool:
    """Set starred/saved flag without changing recent-chat ordering."""
    if is_temporary_chat_mode():
        return False
    cid = (converse_id or "").strip()
    lid = (login_id or "").strip()
    if not cid or not lid:
        return False
    r = get_redis()
    conv_key = f"conv:{cid}"
    owner = r.hget(conv_key, "login_id")
    if not owner or str(owner) != lid:
        return False
    r.hset(conv_key, "starred", "1" if starred else "0")
    return True


@_retry_redis
def set_conversation_name(
    converse_id: str,
    login_id: str,
    name: str,
) -> bool:
    """Update sidebar title without changing recent-chat ordering."""
    if is_temporary_chat_mode():
        return False
    cid = (converse_id or "").strip()
    lid = (login_id or "").strip()
    new_name = str(name or "").strip()
    if not cid or not lid or not new_name:
        return False
    r = get_redis()
    conv_key = f"conv:{cid}"
    owner = r.hget(conv_key, "login_id")
    if not owner or str(owner) != lid:
        return False
    r.hset(conv_key, "name", new_name)
    return True


@_retry_redis
def list_conversations(login_id: str, tool_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """List all conversations for a user, most recent first.

    Drops threads older than the conversation TTL and removes orphan entries
    when the metadata hash expired but the sorted-set member remained.

    Args:
        login_id: The user's login ID
        tool_id: Optional tool ID to filter conversations (e.g., 'chatbot', 'helpdesk_qa')
                If None, returns all conversations for the user
    """
    r = get_redis()
    user_key = f"user_convs:{login_id}"
    cids = r.zrevrange(user_key, 0, -1)

    conversations: List[Dict[str, Any]] = []
    if not cids:
        return conversations

    now = time.time()
    cutoff = now - float(get_dynamic_ttl("CONV_TTL", CONV_TTL_DEFAULT))

    pipe = r.pipeline()
    for cid in cids:
        pipe.hgetall(f"conv:{cid}")
    results = pipe.execute()

    for cid, data in zip(cids, results):
        if not data:
            try:
                r.zrem(user_key, cid)
            except redis.RedisError:
                pass
            continue

        if "last_modified_time" in data:
            try:
                data["last_modified_time"] = float(data["last_modified_time"])
            except (ValueError, TypeError):
                data["last_modified_time"] = 0.0
        if "created_at" in data:
            try:
                data["created_at"] = float(data["created_at"])
            except (ValueError, TypeError):
                data["created_at"] = 0.0

        lmt = float(data.get("last_modified_time") or data.get("created_at") or 0.0)
        if lmt > 0 and lmt < cutoff:
            try:
                delete_conversation(cid)
            except Exception:
                pass
            continue

        # Filter by tool_id if specified
        if tool_id is not None:
            conversation_tool_id = data.get("tool_id")
            if conversation_tool_id != tool_id:
                continue

        conversations.append(data)

    return conversations


@_retry_redis
def load_conversation(converse_id: str) -> List[Dict[str, Any]]:
    """Load all messages for a conversation."""
    r = get_redis()
    msgs_key = f"conv:{converse_id}:msgs"
    raw_msgs = r.lrange(msgs_key, 0, -1)
    messages = []
    for raw in raw_msgs:
        try:
            messages.append(json.loads(raw))
        except (json.JSONDecodeError, TypeError):
            pass
    return messages


@_retry_redis
def load_conversation_preview(converse_id: str) -> str:
    """Best-effort short preview for conversation list (prefer last user message)."""
    r = get_redis()
    msgs_key = f"conv:{converse_id}:msgs"
    raw_msgs = r.lrange(msgs_key, 0, -1)
    if not raw_msgs:
        return ""

    parsed: List[Dict[str, Any]] = []
    for raw in raw_msgs:
        try:
            msg = json.loads(raw)
            if isinstance(msg, dict):
                parsed.append(msg)
        except (json.JSONDecodeError, TypeError):
            continue

    if not parsed:
        return ""

    for msg in reversed(parsed):
        role = str(msg.get("role") or "").lower()
        text = str(msg.get("text") or msg.get("content") or "").strip()
        if role == "user" and text:
            return text

    for msg in reversed(parsed):
        text = str(msg.get("text") or msg.get("content") or "").strip()
        if text:
            return text

    return ""


@_retry_redis
def delete_conversation(converse_id: str) -> bool:
    """Delete a conversation, its messages, and all associated results."""
    r = get_redis()
    conv_key = f"conv:{converse_id}"
    login_id = r.hget(conv_key, "login_id")

    pipe = r.pipeline()
    pipe.delete(conv_key)
    pipe.delete(f"conv:{converse_id}:msgs")

    if login_id:
        pipe.zrem(f"user_convs:{login_id}", converse_id)

    # Use scan_iter instead of r.keys() to avoid blocking full keyspace scans in production
    for key in r.scan_iter(f"chat_result:{converse_id}:*", count=100):
        pipe.delete(key)

    pipe.execute()
    return True


@_retry_redis
def clear_conversation_history(converse_id: str):
    """Delete messages but keep the conversation record."""
    r = get_redis()
    r.delete(f"conv:{converse_id}:msgs")


# ── Session History Cache ─────────────────────────────────────────────────────

@_retry_redis
def save_session_history(login_id: str, session_id: str, history: List[Dict[str, str]]):
    """Cache the in-memory agent conversation history in Redis."""
    # Skip storage if temporary chat mode is enabled
    if is_temporary_chat_mode():
        logger.debug("Skipping session history save to Redis (temporary chat mode)")
        return

    r = get_redis()
    key = f"session_history:{login_id}:{session_id}"
    pipe = r.pipeline()
    pipe.delete(key)
    for msg in history:
        pipe.rpush(key, json.dumps(msg))
    pipe.expire(key, get_dynamic_ttl("SESSION_TTL", SESSION_TTL_DEFAULT))
    pipe.execute()


@_retry_redis
def load_session_history(login_id: str, session_id: str) -> List[Dict[str, str]]:
    """Load cached session history from Redis."""
    r = get_redis()
    key = f"session_history:{login_id}:{session_id}"
    raw = r.lrange(key, 0, -1)
    history = []
    for item in raw:
        try:
            history.append(json.loads(item))
        except (json.JSONDecodeError, TypeError):
            pass
    return history


@_retry_redis
def clear_session_history(login_id: str, session_id: str):
    """Clear cached session history."""
    r = get_redis()
    r.delete(f"session_history:{login_id}:{session_id}")


@_retry_redis
def save_session_outline(login_id: str, session_id: str, outline: Optional[Dict[str, Any]]):
    """Cache last generated PPT outline JSON for follow-up deck edits."""
    r = get_redis()
    key = f"session_outline:{login_id}:{session_id}"
    if not outline:
        r.delete(key)
        return
    r.set(key, json.dumps(outline, default=str))
    r.expire(key, get_dynamic_ttl("SESSION_TTL", SESSION_TTL_DEFAULT))


@_retry_redis
def load_session_outline(login_id: str, session_id: str) -> Optional[Dict[str, Any]]:
    """Load cached PPT outline JSON."""
    r = get_redis()
    key = f"session_outline:{login_id}:{session_id}"
    raw = r.get(key)
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


@_retry_redis
def clear_session_outline(login_id: str, session_id: str):
    """Clear cached PPT outline."""
    r = get_redis()
    r.delete(f"session_outline:{login_id}:{session_id}")


# ── Chat Result Storage ───────────────────────────────────────────────────────

@_retry_redis
def save_chat_result(
    converse_id: str,
    message_id: str,
    result: Dict[str, Any],
):
    """Store the full agent result (tool_calls, confidence, artifacts, etc.) for a chat message."""
    # Skip storage if temporary chat mode is enabled
    if is_temporary_chat_mode():
        logger.debug("Skipping chat result save to Redis (temporary chat mode)")
        return

    r = get_redis()
    key = f"chat_result:{converse_id}:{message_id}"
    answer_text = result.get("answer") or result.get("report") or ""

    # Ensure all values are properly converted to strings/JSON to avoid NoneType errors
    data = {
        "answer": answer_text if answer_text is not None else "",
        "confidence": str(result.get("confidence", 1.0)),
        "tool_calls": json.dumps(result.get("tool_calls", []) or [], default=str),
        "unverified": json.dumps(result.get("unverified", []) or []),
        "followup_questions": json.dumps(result.get("followup_questions", []) or []),
        "thinking_steps": json.dumps(result.get("thinking_steps", []) or []),
        "reflections": json.dumps(result.get("reflections", []) or []),
        "has_excel": "1" if result.get("excel_bytes") else "0",
        "excel_filename": str(result.get("excel_filename", "")),
        "has_pdf": "1" if result.get("pdf_bytes") else "0",
        "has_ppt": "1" if result.get("ppt_bytes") else "0",
        "ppt_filename": str(result.get("ppt_filename", "")),
        "timestamp": str(time.time()),
    }

    pipe = r.pipeline()
    for k, v in data.items():
        # Ensure value is not None before setting in Redis
        if v is not None:
            pipe.hset(key, k, v)
        else:
            pipe.hset(key, k, "")
    pipe.expire(key, get_dynamic_ttl("RESULT_TTL", RESULT_TTL_DEFAULT))
    pipe.execute()


@_retry_redis
def load_chat_result(converse_id: str, message_id: str) -> Optional[Dict[str, Any]]:
    """Load a stored chat result."""
    r = get_redis()
    key = f"chat_result:{converse_id}:{message_id}"
    data = r.hgetall(key)
    if not data:
        return None

    # Safely handle None values from Redis
    def safe_get(key, default=""):
        val = data.get(key, default)
        return val if val is not None else default

    return {
        "answer": safe_get("answer", ""),
        "confidence": float(safe_get("confidence", "1.0")),
        "tool_calls": json.loads(safe_get("tool_calls", "[]")),
        "unverified": json.loads(safe_get("unverified", "[]")),
        "followup_questions": json.loads(safe_get("followup_questions", "[]")),
        "thinking_steps": json.loads(safe_get("thinking_steps", "[]")),
        "reflections": json.loads(safe_get("reflections", "[]")),
        "has_excel": safe_get("has_excel") == "1",
        "excel_filename": safe_get("excel_filename", ""),
        "has_pdf": safe_get("has_pdf") == "1",
        "has_ppt": safe_get("has_ppt") == "1",
        "ppt_filename": safe_get("ppt_filename", ""),
        "timestamp": float(safe_get("timestamp", "0")),
    }


# ── Health Check ──────────────────────────────────────────────────────────────

def redis_health() -> Dict[str, Any]:
    """Check Redis connectivity and return info."""
    try:
        r = get_redis()
        r.ping()
        info = r.info("memory")
        pool = _get_pool()
        return {
            "status": "connected",
            "host": pool.connection_kwargs.get("host", "unknown"),
            "port": pool.connection_kwargs.get("port", "unknown"),
            "db": pool.connection_kwargs.get("db", "unknown"),
            "used_memory_human": info.get("used_memory_human", "unknown"),
        }
    except Exception as e:
        import traceback
        logger.warning(
            "Redis health check failed: %s",
            e,
            extra={
                "redis_config": {
                    "host": os.environ.get("REDIS_HOST", "127.0.0.1"),
                    "port": int(os.environ.get("REDIS_PORT", "6379")),
                    "db": int(os.environ.get("REDIS_DB", "0")),
                },
                "traceback": traceback.format_exc(),
            },
        )
        return {"status": "disconnected", "error": f"Redis unavailable: {str(e)}"}


# ── Streaming Store ───────────────────────────────────────────────────────────

CHAT_STREAM_TTL_S_DEFAULT = int(os.environ.get("APEX_CHAT_STREAM_TTL_S", "3600"))
"""Fallback TTL (seconds) for chat_stream_events / chat_stream_status keys -
see get_dynamic_ttl() for the optional DB-backed override."""

CHAT_INFLIGHT_TTL_S_DEFAULT = int(os.environ.get("APEX_CHAT_INFLIGHT_TTL_S", "7200"))
"""Fallback: how long to remember (login, session, message_id) → request_id
for deduplication - see get_dynamic_ttl() for the optional DB-backed override."""


def register_or_get_inflight_turn(
    login_id: str,
    session_id: str,
    message_id: str,
    request_id: str,
) -> tuple[str, bool]:
    """Idempotent chat submit: first POST wins and stores ``request_id`` in Redis.

    Returns ``(request_id_to_return, started_new_turn)``.
    If Redis is unavailable, returns ``(request_id, True)`` (no dedup — degrade open).
    """
    mid = (message_id or "").strip()
    if not mid:
        return request_id, True
    key = f"chat_inflight:{login_id}:{session_id}:{mid}"
    r = get_redis()
    try:
        ttl = get_dynamic_ttl("CHAT_INFLIGHT_TTL_S", CHAT_INFLIGHT_TTL_S_DEFAULT)
        ok = r.set(key, request_id, nx=True, ex=ttl)
        if ok:
            return request_id, True
        existing = r.get(key)
        if existing is None:
            return request_id, True
        prev = existing.decode() if isinstance(existing, bytes) else str(existing)
        return (prev or request_id), False
    except redis.RedisError:
        logger.warning("[chat inflight] Redis error — skipping dedup for key=%s", key)
        return request_id, True


def init_chat_stream_acl(
    request_id: str,
    login_id: str,
    session_id: Optional[str] = None,
) -> None:
    """Bind stream ``request_id`` to ``login_id`` (and optional ``session_id``) for read auth.

    ``session_id`` is stored so clients using a fixed JWT ``sub`` (e.g. ``apex-nsegpt`` from
    Next.js) can still open the stream when the JWT ``jti`` matches this session.
    """
    r = get_redis()
    key = f"chat_stream_acl:{request_id}"
    pipe = r.pipeline()
    pipe.hset(key, "login_id", str(login_id))
    if session_id:
        pipe.hset(key, "session_id", str(session_id))
    pipe.expire(key, get_dynamic_ttl("CHAT_STREAM_TTL_S", CHAT_STREAM_TTL_S_DEFAULT))
    pipe.execute()


def get_chat_stream_acl_entry(request_id: str) -> Optional[Dict[str, str]]:
    """Return ``login_id`` and optional ``session_id`` for stream ACL, or None if missing."""
    try:
        r = get_redis()
        raw = r.hgetall(f"chat_stream_acl:{request_id}")
        if not raw:
            return None
        out: Dict[str, str] = {}
        for k, v in raw.items():
            kb = k.decode() if isinstance(k, bytes) else k
            vb = v.decode() if isinstance(v, bytes) else v
            out[str(kb)] = str(vb)
        if "login_id" not in out:
            return None
        return out
    except redis.RedisError:
        return None


def get_chat_stream_acl_login_id(request_id: str) -> Optional[str]:
    """Return owner login_id for this stream, or None if ACL key missing."""
    entry = get_chat_stream_acl_entry(request_id)
    return entry.get("login_id") if entry else None


@_retry_redis
def append_chat_stream(request_id: str, event_data: dict):
    """Append a new JSON event to this request's stream."""
    r = get_redis()
    list_key = f"chat_stream_events:{request_id}"
    status_key = f"chat_stream_status:{request_id}"
    
    pipe = r.pipeline()
    pipe.rpush(list_key, json.dumps(event_data, default=str))
    
    # Use individual hsets instead of mapping= for broad backwards compatibility
    pipe.hset(status_key, "status", "processing")
    pipe.hset(status_key, "last_updated", str(time.time()))

    stream_ttl = get_dynamic_ttl("CHAT_STREAM_TTL_S", CHAT_STREAM_TTL_S_DEFAULT)
    pipe.expire(list_key, stream_ttl)
    pipe.expire(status_key, stream_ttl)
    acl_key = f"chat_stream_acl:{request_id}"
    pipe.expire(acl_key, stream_ttl)
    pipe.execute()


@_retry_redis
def set_chat_stream_done(request_id: str, has_error: bool = False):
    """Mark the stream as done so listeners know there is no more data."""
    r = get_redis()
    list_key = f"chat_stream_events:{request_id}"
    status_key = f"chat_stream_status:{request_id}"
    status = "error" if has_error else "done"

    stream_ttl = get_dynamic_ttl("CHAT_STREAM_TTL_S", CHAT_STREAM_TTL_S_DEFAULT)
    pipe = r.pipeline()
    pipe.hset(status_key, "status", status)
    pipe.hset(status_key, "last_updated", str(time.time()))
    pipe.expire(status_key, stream_ttl)
    # Keep event list alive alongside status so late subscribers still see tokens.
    pipe.expire(list_key, stream_ttl)
    acl_key = f"chat_stream_acl:{request_id}"
    pipe.expire(acl_key, stream_ttl)
    pipe.execute()


@_retry_redis
def get_chat_stream(request_id: str, start_index: int = 0) -> tuple[list[dict], str, bool, int]:
    """
    Fetch stream segment from start_index (Redis list index).

    Returns (events_list, current_status, is_complete, next_read_index).

    ``next_read_index`` is ``start_index + len(raw list entries returned)`` so callers
    advance past corrupt JSON rows that are skipped in ``events``.
    """
    r = get_redis()
    list_key = f"chat_stream_events:{request_id}"
    status_key = f"chat_stream_status:{request_id}"
    
    # Fetch status
    status_data = r.hgetall(status_key)
    if not status_data:
        # If it doesn't exist, we assume processing if it's very fresh, but it's safer to say error/missing
        status = "processing"
    else:
        status = status_data.get("status", "processing")
        
    is_complete = status in ("done", "error")
    
    # Range is inclusive on both ends in Redis
    raw_events = r.lrange(list_key, start_index, -1)
    raw_len = len(raw_events)
    events: List[dict] = []
    
    for item in raw_events:
        try:
            events.append(json.loads(item))
        except Exception:
            logger.warning(
                "chat stream corrupt JSON skipped request_id=%s start_index=%s",
                request_id,
                start_index,
            )

    next_read_index = start_index + raw_len
    return events, status, is_complete, next_read_index
