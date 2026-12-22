"""Minimal production audit trail: user id + surface + feature (no message bodies).

- **Rotation:** one file per calendar day, **7 backups** retained (8 days including today).
- **Path:** ``APEX_AUDIT_LOG_DIR`` (default: ``apex_backend/logs``, with every other backend log).
- **Disable:** ``APEX_AUDIT_ENABLED=0``.
- **Format:** Structured JSON lines, including request_id for correlation.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from logging.handlers import TimedRotatingFileHandler
from typing import TYPE_CHECKING, Any, Dict, Optional

from app.core.logging.structured_logging import get_logger, request_id_var

if TYPE_CHECKING:  # type hint only, avoids an import cycle
    from app.models import ChatInstruction
from app.shared.paths import repo_root

_audit_lock = threading.Lock()
_audit_logger: Optional[logging.Logger] = None
_struct_logger = get_logger("apex.audit")


def _default_log_dir() -> str:
    return str(repo_root() / "logs")


def get_audit_logger() -> logging.Logger:
    global _audit_logger
    if _audit_logger is not None:
        return _audit_logger

    raw = (os.environ.get("APEX_AUDIT_LOG_DIR") or "").strip()
    log_dir = raw if raw else _default_log_dir()
    os.makedirs(log_dir, exist_ok=True)
    path = os.path.join(log_dir, "apex-audit.log")

    logger = logging.getLogger("apex.audit.file")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    handler = TimedRotatingFileHandler(
        path,
        when="midnight",
        interval=1,
        backupCount=7,
        encoding="utf-8",
        utc=False,
    )
    # Each line is a JSON object for easy parsing by log aggregators
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)

    _audit_logger = logger
    return logger


def _normalize_user(login_id: str) -> str:
    s = (login_id or "").strip() or "anonymous"
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:128]


def _normalize_feature(feature: str) -> str:
    f = (feature or "unknown").strip().lower()
    f = re.sub(r"[^a-z0-9_\-]", "_", f)
    f = re.sub(r"_+", "_", f).strip("_")
    return (f[:64] or "unknown")


def record_audit(user: str, surface: str, feature: str) -> None:
    """Log one structured JSON audit event."""
    enabled = os.environ.get("APEX_AUDIT_ENABLED", "1").strip().lower()
    if enabled in ("0", "false", "no", "off"):
        return

    safe_user = _normalize_user(user)
    surf = surface if surface in ("frontend", "backend") else "backend"
    feat = _normalize_feature(feature)
    req_id = request_id_var.get(None) or "-"

    # Prepare the log record
    record = json.dumps({
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "user": safe_user,
        "surface": surf,
        "feature": feat,
        "request_id": req_id,
    })

    # Store in file (permanent storage)
    with _audit_lock:
        get_audit_logger().info(record)

    # Store in database (permanent storage)
    try:
        from app.features.marketplace.database import SessionLocal, record_audit_to_db
        db = SessionLocal()
        record_audit_to_db(db, safe_user, surf, feat, req_id)
        db.close()
    except Exception as e:
        _struct_logger.warning(f"Database audit logging failed: {e}")
        # Continue - file logging already succeeded

    # Also emit to structured stdout logger for aggregator pickup
    _struct_logger.info(
        "AUDIT user=%s surface=%s feature=%s",
        safe_user, surf, feat,
        extra={"audit_user": safe_user, "audit_surface": surf, "audit_feature": feat},
    )


def record_audit_from_chat(body: Dict[str, Any], instruction: "ChatInstruction") -> None:
    """Derive feature from Next.js / chat payload and log."""
    user = _normalize_user(getattr(instruction, "login_id", None) or body.get("user") or "default_user")
    feature = _feature_from_chat(body, instruction)
    record_audit(user, "backend", feature)


def _feature_from_chat(body: Dict[str, Any], instruction: Any) -> str:
    tid = str(body.get("tool_id") or "").lower()
    if tid in ("helpdesk_qa", "document_qa"):
        return "chat"

    hint = (instruction.hint or body.get("action") or "").strip().lower()
    if hint == "image summary":
        return "image_summary"
    if hint == "pdf summary":
        return "pdf_summary"
    if "control_key-dialog" in hint or "tone-formal" in hint:
        return "email_assistant"
    if "control_key-mom" in hint or "request_type-bubble" in hint:
        return "meeting_notes"
    if hint == "code debugger":
        return "code_debugger"

    mode = str(body.get("mode") or getattr(instruction, "mode", "") or "chat").lower()
    if mode == "ppt":
        return "ppt"
    if mode == "research":
        return "research"
    if mode == "presentation":
        return "presentation"
    if mode == "deep research":
        return "deep_research"
    return "chat"


def record_audit_upload(login_id: str, usecase_id: str) -> None:
    user = _normalize_user(login_id)
    uc = _normalize_feature(usecase_id.replace(" ", "_"))
    record_audit(user, "backend", f"upload_{uc}")
