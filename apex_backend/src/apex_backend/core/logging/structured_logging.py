"""Structured JSON logging configuration for APEX backend.
  
All modules should use get_logger(__name__) instead of logging.getLogger directly.
This module must be imported BEFORE any other apex_backend module so the root
logger is configured in JSON mode first.

Fields included in every log line:
  timestamp, level, logger, message, request_id (from contextvars if available)

This module also redirects stdout/stderr to capture print() statements and other
output that bypasses the logging system.
"""

from __future__ import annotations

import contextvars
import logging
import os
import sys
import threading
from io import StringIO
from logging.handlers import TimedRotatingFileHandler
from typing import Optional, TextIO

# ContextVar that holds the current request_id — set by middleware_logging.py
request_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "request_id", default=None
)

# Module-level reference to the redirector to keep it alive
_stdout_stderr_redirector: Optional[_StdoutStderrRedirector] = None


class _RequestIdFilter(logging.Filter):
    """Inject request_id from the context var into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get(None) or "-"
        return True


def configure_logging() -> None:
    """Configure the root logger once at application startup.

    - JSON format when python-json-logger is available (production).
    - Plain text fallback for development / environments without the package.
    - Logs are written to both stdout and a rotating file (apex-backend.log).
    """
    level_name = os.environ.get("APEX_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    root = logging.getLogger()
    if root.handlers:
        # Already configured (e.g., uvicorn reloads) — just update level.
        root.setLevel(level)
        return

    root.setLevel(level)

    try:
        from pythonjsonlogger import jsonlogger  # type: ignore

        formatter = jsonlogger.JsonFormatter(
            fmt="%(asctime)s %(levelname)s %(name)s %(request_id)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
            rename_fields={"asctime": "timestamp", "levelname": "level", "name": "logger"},
        )
    except ImportError:
        # Graceful fallback — plain text (still includes request_id)
        formatter = logging.Formatter(
            fmt="%(asctime)s %(levelname)s [%(name)s] [req=%(request_id)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )

    # Get log directory
    log_dir = str(__import__("apex_backend.libs.paths", fromlist=["repo_root"]).repo_root() / "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "apex-backend.log")

    # Create file handler with daily rotation (keeps 30 days of logs)
    file_handler = TimedRotatingFileHandler(
        log_file,
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
        utc=False,
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(_RequestIdFilter())

    # Create stdout handler
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setFormatter(formatter)
    stdout_handler.addFilter(_RequestIdFilter())

    # Add both handlers to root logger
    root.addHandler(file_handler)
    root.addHandler(stdout_handler)
    root.propagate = False

    # Redirect stdout/stderr to capture print() statements and other output
    _redirect_stdout_stderr(file_handler, formatter)


class _StdoutStderrRedirector:
    """Redirects stdout/stderr to a logging handler, capturing print() output."""

    def __init__(self, handler: logging.Handler, formatter: logging.Formatter):
        self.handler = handler
        self.formatter = formatter
        self._buffer = ""
        self._lock = threading.Lock()
        self._original_stdout = sys.stdout
        self._original_stderr = sys.stderr

    def _write_to_log(self, message: str, is_stderr: bool = False) -> None:
        """Write a message to the log handler."""
        level = logging.ERROR if is_stderr else logging.INFO
        record = logging.LogRecord(
            name="stdout",
            level=level,
            pathname="",
            lineno=0,
            msg=message.rstrip("\n"),
            args=(),
            exc_info=None,
        )
        record.request_id = request_id_var.get(None) or "-"
        if self.handler.filters:
            if not all(f.filter(record) for f in self.handler.filters):
                return
        self.handler.emit(record)

    def write(self, text: str | bytes) -> None:
        """Write text to stdout/stderr, also logging it.
        
        Handles both str and bytes input. For bytes, attempts UTF-8 decoding
        with error replacement for invalid sequences.
        """
        if not text:
            return
        
        # Handle bytes input (e.g., from Oracle client error messages)
        if isinstance(text, bytes):
            try:
                text = text.decode('utf-8', errors='replace')
            except Exception:
                # Fallback: decode with latin-1 which accepts all byte values
                text = text.decode('latin-1', errors='replace')
        
        with self._lock:
            self._buffer += text
            # Process complete lines
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                if line.strip():  # Skip empty lines
                    self._write_to_log(line, is_stderr=sys.stderr == self)

    def flush(self) -> None:
        """Flush any remaining buffered output."""
        with self._lock:
            if self._buffer.strip():
                self._write_to_log(self._buffer, is_stderr=sys.stderr == self)
            self._buffer = ""
            if hasattr(self._original_stdout, "flush"):
                self._original_stdout.flush()
            if hasattr(self._original_stderr, "flush"):
                self._original_stderr.flush()

    def isatty(self) -> bool:
        """uvicorn's log formatter calls sys.stdout.isatty(); we are not a terminal."""
        return False

def _redirect_stdout_stderr(handler: logging.Handler, formatter: logging.Formatter) -> None:
    """Redirect stdout and stderr to capture print() statements."""
    global _stdout_stderr_redirector
    redirector = _StdoutStderrRedirector(handler, formatter)
    sys.stdout = redirector
    # Don't wrap stderr - leave it for Oracle client compatibility
    # sys.stderr = redirector
    # Keep a reference to the redirector to prevent garbage collection
    _stdout_stderr_redirector = redirector


#def _redirect_stdout_stderr(handler: logging.Handler, formatter: logging.Formatter) -> None:
#    """Redirect stdout and stderr to capture print() statements."""
#    global _stdout_stderr_redirector
#    redirector = _StdoutStderrRedirector(handler, formatter)
#    sys.stdout = redirector
#    sys.stderr = redirector
#    # Keep a reference to the redirector to prevent garbage collection
#    _stdout_stderr_redirector = redirector


def get_logger(name: str) -> logging.Logger:
    """Return a logger with the request_id filter already attached.

    Usage:
        from apex_backend.core.logging.structured_logging import get_logger
        logger = get_logger(__name__)
    """
    log = logging.getLogger(name)
    # Idempotent: only add the filter if not already present
    if not any(isinstance(f, _RequestIdFilter) for f in log.filters):
        log.addFilter(_RequestIdFilter())
    return log
