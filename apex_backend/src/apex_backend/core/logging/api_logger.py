"""Enhanced API Logger for APEX Backend

This module provides comprehensive logging for all API calls, user interactions,
and system events. It captures detailed information including timestamps, user actions,
API endpoints, request methods, parameters, and responses.

Features:
- Structured JSON logging for easy parsing and analysis
- API call tracking with request/response details
- User interaction logging
- System event tracking
- Searchable and filterable log format
- Terminal display for specific events (e.g., "nsegtp" tab clicks)
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import datetime
from typing import Any, Dict, Optional, Union
from logging.handlers import TimedRotatingFileHandler

from apex_backend.core.logging.structured_logging import get_logger, request_id_var

# Logger instances
_api_logger: Optional[logging.Logger] = None
_terminal_logger: Optional[logging.Logger] = None
_interaction_logger: Optional[logging.Logger] = None

# Configuration
LOG_DIR = str(__import__("apex_backend.libs.paths", fromlist=["repo_root"]).repo_root() / "logs")
API_LOG_FILE = os.path.join(LOG_DIR, "apex-api.log")
INTERACTION_LOG_FILE = os.path.join(LOG_DIR, "apex-interactions.log")
TERMINAL_LOG_FILE = os.path.join(LOG_DIR, "apex-terminal.log")

# Ensure log directory exists
os.makedirs(LOG_DIR, exist_ok=True)

def get_api_logger() -> logging.Logger:
    """Get or create the API logger instance."""
    global _api_logger
    if _api_logger is not None:
        return _api_logger

    logger = logging.getLogger("apex.api")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    # File handler with daily rotation
    handler = TimedRotatingFileHandler(
        API_LOG_FILE,
        when="midnight",
        interval=1,
        backupCount=30,  # Keep 30 days of logs
        encoding="utf-8",
        utc=False,
    )

    # JSON formatter for structured logging
    formatter = logging.Formatter("%(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    _api_logger = logger
    return logger

def get_interaction_logger() -> logging.Logger:
    """Get or create the user interaction logger instance."""
    global _interaction_logger
    if _interaction_logger is not None:
        return _interaction_logger

    logger = logging.getLogger("apex.interactions")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    # File handler with daily rotation
    handler = TimedRotatingFileHandler(
        INTERACTION_LOG_FILE,
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
        utc=False,
    )

    formatter = logging.Formatter("%(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    _interaction_logger = logger
    return logger

def get_terminal_logger() -> logging.Logger:
    """Get or create the terminal display logger instance."""
    global _terminal_logger
    if _terminal_logger is not None:
        return _terminal_logger

    logger = logging.getLogger("apex.terminal")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    # Terminal handler - outputs to stdout for real-time display
    terminal_handler = logging.StreamHandler()
    terminal_handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(terminal_handler)

    # File handler for persistence
    file_handler = TimedRotatingFileHandler(
        TERMINAL_LOG_FILE,
        when="midnight",
        interval=1,
        backupCount=7,
        encoding="utf-8",
        utc=False,
    )
    file_handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(file_handler)

    _terminal_logger = logger
    return logger

def log_api_call(
    endpoint: str,
    method: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    response_status: Optional[int] = None,
    response_data: Optional[Any] = None,
    user_id: Optional[str] = None,
    duration_ms: Optional[float] = None,
    error: Optional[Exception] = None,
) -> None:
    """
    Log an API call with detailed information.

    Args:
        endpoint: API endpoint path (e.g., "/chat", "/marketplace/items")
        method: HTTP method (GET, POST, PUT, DELETE, etc.)
        params: Request parameters/query params
        headers: Request headers
        response_status: HTTP response status code
        response_data: Response data (will be truncated for large payloads)
        user_id: User identifier
        duration_ms: Request processing duration in milliseconds
        error: Exception if the call failed
    """
    logger = get_api_logger()
    request_id = request_id_var.get(None) or str(uuid.uuid4())

    log_entry = {
        "timestamp": datetime.utcnow().isoformat(),
        "request_id": request_id,
        "endpoint": endpoint,
        "method": method,
        "user_id": user_id or "anonymous",
        "params": params or {},
        "headers": headers or {},
        "response_status": response_status,
        "duration_ms": duration_ms,
        "error": str(error) if error else None,
    }

    # Add response data if available (truncate large payloads)
    if response_data is not None:
        try:
            if isinstance(response_data, (dict, list)):
                data_str = json.dumps(response_data, default=str)
                log_entry["response_data"] = data_str[:2000] + "..." if len(data_str) > 2000 else data_str
            else:
                log_entry["response_data"] = str(response_data)[:2000]
        except Exception:
            log_entry["response_data"] = "[unserializable]"

    logger.info(json.dumps(log_entry))

def log_user_interaction(
    user_id: str,
    action: str,
    feature: str,
    metadata: Optional[Dict[str, Any]] = None,
    timestamp: Optional[datetime] = None,
    request_id: Optional[str] = None,
    skip_db_persistence: bool = False,
) -> None:
    """
    Log user interactions with the system.

    Args:
        user_id: User identifier
        action: Type of action (e.g., "click", "submit", "view")
        feature: Feature being used (e.g., "chat", "image_summary", "marketplace")
        metadata: Additional context about the interaction
        timestamp: When the interaction occurred (defaults to now)
        request_id: Request ID for idempotency (optional)
        skip_db_persistence: Skip database persistence (default: False)
    """
    logger = get_interaction_logger()
    timestamp = timestamp or datetime.utcnow()
    request_id = request_id or request_id_var.get(None) or str(uuid.uuid4())

    log_entry = {
        "timestamp": timestamp.isoformat(),
        "user_id": user_id,
        "action": action,
        "feature": feature,
        "metadata": metadata or {},
        "request_id": request_id,
    }

    logger.info(json.dumps(log_entry))

    # Also persist to database for Mail_Apex tracking (unless skipped)
    if not skip_db_persistence:
        try:
            from apex_backend.auto_log_ingestor import ingest_log_to_db

            # Ingest log automatically to database
            ingest_log_to_db(
                user_id=user_id,
                feature=feature,
                timestamp=timestamp
            )
        except Exception as e:
            # Don't fail the main logging if database persistence fails
            logger.warning(f"Database persistence failed: {e}")

def log_system_event(
    event_type: str,
    severity: str = "INFO",
    message: str = "",
    context: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Log system-level events.

    Args:
        event_type: Type of system event (e.g., "startup", "shutdown", "error")
        severity: Severity level (INFO, WARNING, ERROR, CRITICAL)
        message: Description of the event
        context: Additional context
    """
    logger = get_logger("apex.system")
    context = context or {}

    log_entry = {
        "timestamp": datetime.utcnow().isoformat(),
        "event_type": event_type,
        "severity": severity,
        "message": message,
        "context": context,
    }

    logger.info(json.dumps(log_entry))

def display_in_terminal(
    message: str,
    level: str = "INFO",
    feature: Optional[str] = None,
    user_id: Optional[str] = None,
) -> None:
    """
    Display a message in the terminal for real-time monitoring.

    Args:
        message: Message to display
        level: Severity level (INFO, WARNING, ERROR)
        feature: Feature this message relates to
        user_id: User identifier (if applicable)
    """
    logger = get_terminal_logger()

    # Format the terminal message
    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    prefix = f"[{timestamp}] [{level}]"

    if feature:
        prefix += f" [{feature}]"

    if user_id:
        prefix += f" [user:{user_id}]"

    formatted_message = f"{prefix} {message}"

    # Log to both terminal and file
    logger.info(formatted_message)

    # Also log to the main structured logger for correlation
    structured_logger = get_logger("apex.terminal_display")
    structured_logger.info(
        "Terminal display: %s",
        message,
        extra={
            "terminal_level": level,
            "terminal_feature": feature,
            "terminal_user_id": user_id,
        }
    )

def log_nsegtp_tab_click(
    user_id: str,
    tab_name: str,
    api_endpoint: str,
    request_method: str,
    params: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Special handler for "nsegtp" tab clicks that displays API info in terminal.

    Args:
        user_id: User identifier
        tab_name: Name of the tab being clicked (e.g., "nsegtp")
        api_endpoint: API endpoint being hit
        request_method: HTTP method
        params: Request parameters
    """
    # Display in terminal
    params_str = json.dumps(params or {}, default=str) if params else "{}"
    display_message = (
        f"📊 NSEGTP TAB CLICK: User '{user_id}' clicked '{tab_name}' tab\n"
        f"   API: {request_method} {api_endpoint}\n"
        f"   Params: {params_str}"
    )
    display_in_terminal(display_message, "INFO", "nsegtp", user_id)

    # Log the interaction
    log_user_interaction(
        user_id=user_id,
        action="tab_click",
        feature="nsegtp",
        metadata={
            "tab_name": tab_name,
            "api_endpoint": api_endpoint,
            "request_method": request_method,
            "params": params,
        }
    )

    # Log the API call
    log_api_call(
        endpoint=api_endpoint,
        method=request_method,
        params=params,
        user_id=user_id,
    )

def log_image_summary(
    user_id: str,
    image_count: int,
    processing_time_ms: float,
    success: bool,
    error: Optional[str] = None,
) -> None:
    """
    Log image summary operations.

    Args:
        user_id: User identifier
        image_count: Number of images processed
        processing_time_ms: Processing duration in milliseconds
        success: Whether the operation succeeded
        error: Error message if failed
    """
    log_user_interaction(
        user_id=user_id,
        action="image_summary",
        feature="image_summary",
        metadata={
            "image_count": image_count,
            "processing_time_ms": processing_time_ms,
            "success": success,
            "error": error,
        }
    )

    display_in_terminal(
        f"🖼️  Image Summary: User '{user_id}' processed {image_count} image(s) "
        f"in {processing_time_ms:.2f}ms {'✅' if success else '❌'}",
        "INFO" if success else "ERROR",
        "image_summary",
        user_id,
    )

def log_helpdesk_chatbot(
    user_id: str,
    query: str,
    response_length: int,
    processing_time_ms: float,
    departments: Optional[list] = None,
) -> None:
    """
    Log helpdesk chatbot interactions.

    Args:
        user_id: User identifier
        query: User query
        response_length: Length of response in characters
        processing_time_ms: Processing duration
        departments: Departments queried (if applicable)
    """
    log_user_interaction(
        user_id=user_id,
        action="helpdesk_query",
        feature="helpdesk_chatbot",
        metadata={
            "query": query[:200] + "..." if len(query) > 200 else query,
            "response_length": response_length,
            "processing_time_ms": processing_time_ms,
            "departments": departments or [],
        }
    )

    display_in_terminal(
        f"💬 Helpdesk: User '{user_id}' asked about '{query[:50]}...' "
        f"({response_length} chars, {processing_time_ms:.2f}ms)",
        "INFO",
        "helpdesk_chatbot",
        user_id,
    )

def log_marketplace_interaction(
    user_id: str,
    action: str,
    item_id: Optional[str] = None,
    item_name: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Log marketplace interactions.

    Args:
        user_id: User identifier
        action: Type of action (view, purchase, like, etc.)
        item_id: ID of the marketplace item
        item_name: Name of the marketplace item
        metadata: Additional context
    """
    log_user_interaction(
        user_id=user_id,
        action=f"marketplace_{action}",
        feature="marketplace",
        metadata={
            "item_id": item_id,
            "item_name": item_name,
            "action": action,
            **(metadata or {}),
        }
    )

    display_in_terminal(
        f"🛒 Marketplace: User '{user_id}' {action} "
        f"{item_name or item_id or 'an item'}",
        "INFO",
        "marketplace",
        user_id,
    )

def create_log_index() -> None:
    """
    Create an index file for easy log searching and filtering.

    This creates a simple index that can be used to quickly find logs
    by timestamp, user, feature, or other criteria.
    """
    index_file = os.path.join(LOG_DIR, "logs.index.jsonl")

    # This would be called periodically or on startup to index existing logs
    # For now, we'll just create an empty index file
    with open(index_file, "w") as f:
        f.write("[]")  # Empty array, will be populated by indexer

def setup_logging() -> None:
    """Initialize all loggers and create necessary directories."""
    os.makedirs(LOG_DIR, exist_ok=True)
    create_log_index()

    # Configure loggers
    get_api_logger()
    get_interaction_logger()
    get_terminal_logger()

    # Log startup event
    log_system_event(
        event_type="logging_initialized",
        severity="INFO",
        message="Enhanced logging system initialized",
        context={
            "log_directory": LOG_DIR,
            "api_log_file": API_LOG_FILE,
            "interaction_log_file": INTERACTION_LOG_FILE,
            "terminal_log_file": TERMINAL_LOG_FILE,
        }
    )