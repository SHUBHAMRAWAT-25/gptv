"""Request-ID & latency logging middleware for APEX.

What this does:
  1. Reads X-Request-ID from incoming header (frontend propagation) or generates a UUID.
  2. Stores the request_id in a contextvars.ContextVar so every log line in the call
     chain automatically includes it (via _RequestIdFilter in structured_logging.py).
  3. Adds X-Request-ID to the response so clients can correlate logs.
  4. Logs a structured access line at the end of every request:
        {method, path, status_code, latency_ms, request_id}
  5. Extracts and logs user + feature (tool_id) from query parameters for analytics
  6. Writes user_feature logs to a dedicated file: apex-user-feature.log
  7. Persists logs to Oracle database with idempotency support via request_id

Placement: added to app BEFORE route registration in main.py.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from typing import Optional, Tuple

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from apex_backend.core.logging.structured_logging import get_logger, request_id_var
from apex_backend.libs.paths import repo_root

# Database logger import
try:
    from apex_backend.user_feature_db_logger import log_user_feature_to_database
    _DB_LOGGER_AVAILABLE = True
    logging.getLogger("apex.access").info("Database logger available - user feature logs will be written to both file and database")
except ImportError:
    _DB_LOGGER_AVAILABLE = False
    logging.getLogger("apex.access").warning("Database logger not available - user feature logs will only be written to file")

logger = get_logger("apex.access")

# User feature logger configuration
USER_FEATURE_LOG_DIR = str(repo_root() / "logs")  # apex_backend/logs, with every other backend log
USER_FEATURE_LOG_FILE = os.path.join(USER_FEATURE_LOG_DIR, "apex-user-feature.log")

# Ensure log directory exists
os.makedirs(USER_FEATURE_LOG_DIR, exist_ok=True)

# Create user feature logger with file handler
user_feature_logger = get_logger("apex.user_feature")
user_feature_logger.setLevel(logging.INFO)
user_feature_logger.propagate = False

# File handler with daily rotation for user feature logs
user_feature_handler = TimedRotatingFileHandler(
    USER_FEATURE_LOG_FILE,
    when="midnight",
    interval=1,
    backupCount=30,  # Keep 30 days of logs
    encoding="utf-8",
    utc=False,
)
user_feature_handler.setFormatter(logging.Formatter("%(message)s"))
user_feature_logger.addHandler(user_feature_handler)

# Deduplication: track recent log entries to prevent duplicates
# Using a per-second granularity to avoid duplicate logs for the same feature access
# This ensures that only one log entry is written per unique feature access per second
_last_log_entries = {}  # type: dict[str, float]  # key -> timestamp
_LOG_DEDUP_WINDOW = 0.1  # seconds - deduplication window (100ms)
_log_lock = threading.Lock()  # Lock for thread-safe deduplication


def _should_log_entry(user_id: str, feature: str, path: str, method: str) -> bool:
    """
    Check if a log entry should be written based on deduplication rules.
    
    Returns False if the same entry was made within the deduplication window.
    This prevents duplicate logs for the same feature access within a short time period.
    Uses a lock to ensure thread-safe deduplication in async environments.
    """
    log_key = f"{user_id}:{feature}:{path}:{method}"
    current_time = time.time()
    
    with _log_lock:
        if log_key in _last_log_entries:
            time_since_last = current_time - _last_log_entries[log_key]
            if time_since_last < _LOG_DEDUP_WINDOW:
                return False
        
        _last_log_entries[log_key] = current_time
        return True


_MAX_REQ_ID_LEN = 64  # truncate incoming header to prevent log injection


def _sanitize_request_id(raw: str | None) -> str:
    """Accept an incoming X-Request-ID or generate a fresh UUID."""
    if raw:
        cleaned = "".join(c for c in raw if c.isalnum() or c in "-_")
        if cleaned:
            return cleaned[:_MAX_REQ_ID_LEN]
    return uuid.uuid4().hex


def _decode_jwt_user_id(token: str) -> Optional[str]:
    """
    Decode a JWT token to extract the user ID (sub claim).
    
    This function decodes the JWT payload without signature verification,
    allowing us to extract the user_id even if the token is invalid.
    
    Args:
        token: JWT token string
        
    Returns:
        User ID from token's 'sub' claim, or None if invalid
    """
    try:
        from apex_backend.addons.auth.jwt_auth import base64_url_decode
        import json
        
        parts = token.split(".")
        if len(parts) != 3:
            return None
        
        # Decode the payload (second part) without signature verification
        try:
            payload_json = base64_url_decode(parts[1])
            payload = json.loads(payload_json)
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        
        # Try to get user_id from various claims
        user_id = payload.get("sub") or payload.get("user_id") or payload.get("login_id")
        if user_id:
            return str(user_id)
            
    except Exception:
        pass
    return None


def _extract_user_and_feature(request: Request) -> Tuple[Optional[str], Optional[str]]:
    """
    Extract user_id and feature from request query parameters.
    
    Returns:
        Tuple of (user_id, feature) where:
        - user_id is extracted from 'user' or 'login_id' query params
        - feature is extracted from 'tool_id' or inferred from path
    """
    query_params = dict(request.query_params)
    
    # Extract user_id from query params
    user_id = query_params.get("user") or query_params.get("login_id")
    
    # If user_id looks like a JWT token, decode it to get the actual user ID
    if user_id and "." in user_id and len(user_id.split(".")) == 3:
        decoded_user_id = _decode_jwt_user_id(user_id)
        if decoded_user_id:
            user_id = decoded_user_id
    
    # Extract feature from tool_id or infer from path
    # For /conversations endpoint, prioritize path-based detection over tool_id
    # This ensures that opening the chatbot tab logs "chatbot" instead of "helpdesk_qa"
    feature = None
    
    # Check for /conversations endpoint first - prioritize path-based detection
    if request.url.path == "/conversations":
        # For /conversations, infer feature from tool_id only if explicitly set
        # Otherwise, use default "chatbot" as the main chat interface
        tool_id = query_params.get("tool_id")
        if tool_id == "image_summary":
            feature = "image_summary"
        elif tool_id == "helpdesk_qa":
            feature = "helpdesk_qa"
        else:
            # Default to chatbot for /conversations without specific tool_id
            feature = "chatbot"
    elif "image" in request.url.path.lower():
        feature = "image_summary"
    elif "marketplace" in request.url.path.lower() or "agents" in request.url.path.lower():
        feature = "marketplace"
    elif "helpdesk" in request.url.path.lower():
        feature = "helpdesk_qa"
    elif "chat" in request.url.path.lower():
        feature = "chatbot"
    else:
        # Fallback to tool_id if no path-based match
        tool_id = query_params.get("tool_id")
        if tool_id:
            feature = tool_id
    
    return user_id, feature


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Attach request_id to every request and log access + latency."""

    async def dispatch(self, request: Request, call_next):
        req_id = _sanitize_request_id(request.headers.get("X-Request-ID"))

        # Inject into contextvars so all loggers downstream include it automatically
        token = request_id_var.set(req_id)
        t0 = time.perf_counter()

        try:
            response: Response = await call_next(request)
        except Exception:
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            logger.error(
                "Unhandled exception in middleware",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "latency_ms": latency_ms,
                    "request_id": req_id,
                },
            )
            raise
        finally:
            request_id_var.reset(token)

        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        
        # Extract user and feature for analytics
        user_id, feature = _extract_user_and_feature(request)
        
        # Log access with request_id
        logger.info(
            "%s %s %s %.1fms",
            request.method,
            request.url.path,
            response.status_code,
            latency_ms,
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "latency_ms": latency_ms,
                "request_id": req_id,
            },
        )
        
        # Log user + feature interaction if available
        if user_id and feature:
            # Check for duplicate entries within the deduplication window
            if _should_log_entry(user_id, feature, request.url.path, request.method):
                log_entry = {
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
                    "user_id": user_id,
                    "feature": feature,
                    "path": request.url.path,
                    "method": request.method,
                }
                user_feature_logger.info(json.dumps(log_entry))
                
                # Also persist to database with idempotency support
                if _DB_LOGGER_AVAILABLE:
                    try:
                        # Use request_id for idempotency - prevents duplicate inserts
                        logger.info(f"Attempting to persist user feature to database: user_id={user_id}, feature={feature}, request_id={req_id}")
                        log_user_feature_to_database(
                            user_id=user_id,
                            feature=feature,
                            timestamp=log_entry["timestamp"],
                            request_id=req_id,
                            path=request.url.path,
                            method=request.method,
                            auto_create_table=True
                        )
                        logger.info(f"Successfully persisted user feature to database: user_id={user_id}, feature={feature}, request_id={req_id}")
                    except Exception as db_error:
                        # Log database error but don't fail the request
                        logger.error(f"Failed to persist user feature to database: {db_error}", exc_info=True)

        response.headers["X-Request-ID"] = req_id
        return response
