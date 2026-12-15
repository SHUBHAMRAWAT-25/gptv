"""POST /feedback — persist chat feedback into the Oracle ``feedback`` table.

The Oracle ``feedback`` table already exists (do NOT create it). This router
upserts a row keyed by the unique constraint ``uq_feedback_user_msg``
(username, message_id) so a user can re-rate the same message without
violating the constraint.

All Oracle access uses bind variables (``:1, :2, ...``) — never string
concatenation of user input.
"""

import os

import oracledb
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from typing import Literal, Optional

from apex_backend.core.logging.structured_logging import get_logger

logger = get_logger("apex.feedback")

router = APIRouter(tags=["feedback"])

# ── Oracle configuration for the FEEDBACK database.
#    Read from the FEEDBACK_DATABASE_URL environment variable (set in llm.env),
#    e.g. oracle+oracledb://apexdb1:<password>@172.17.180.88:1541/?service_name=apexdb2
#    These are intentionally separate from the shared ORACLE_* vars so the
#    feedback store is not affected by the rest of the backend's Oracle config.
def _parse_feedback_db_url():
    """Parse the FEEDBACK_DATABASE_URL environment variable into connection components.

    Handles special characters (e.g. '#') in the password that would break
    standard URL parsing (where '#' denotes a fragment).
    """
    db_url = os.environ.get("FEEDBACK_DATABASE_URL", "")
    if not db_url:
        raise ValueError("FEEDBACK_DATABASE_URL environment variable is not set")

    # Strip the scheme prefix (oracle+oracledb://)
    if "://" in db_url:
        db_url = db_url.split("://", 1)[1]

    # Split credentials from host:port/query using the last '@'
    if "@" in db_url:
        credentials, host_part = db_url.rsplit("@", 1)
        # Split user from password using the first ':'
        if ":" in credentials:
            user, password = credentials.split(":", 1)
        else:
            user, password = credentials, ""
    else:
        user, password = "", ""
        host_part = db_url

    # Split host:port from query string
    if "?" in host_part:
        host_port, query = host_part.split("?", 1)
    else:
        host_port, query = host_part, ""

    # Strip any path component (e.g. the '/' in 'host:port/?service_name=...')
    host_port = host_port.split("/", 1)[0]

    # Split host from port using the last ':'
    if ":" in host_port:
        host, port_str = host_port.rsplit(":", 1)
        port = int(port_str)
    else:
        host = host_port
        port = 1521  # Oracle default port

    # Parse service_name from query string
    service_name = None
    for param in query.split("&"):
        if param.startswith("service_name="):
            service_name = param.split("=", 1)[1]
            break

    return {
        "host": host,
        "port": port,
        "service_name": service_name,
        "user": user,
        "password": password,
    }

ORACLE_CONFIG = _parse_feedback_db_url()

# Maximum length of the feedback_text column (VARCHAR2(4000)).
_FEEDBACK_TEXT_MAX_LEN = 4000

class FeedbackRequest(BaseModel):
    """Request body for POST /feedback."""

    review: Literal["positive", "negative"]
    feedback_text: Optional[str] = None
    username: str
    message_id: str

def _get_oracle_connection():
    """Create and return an Oracle connection (thin mode; thick optional)."""
    try:
        try:
            oracledb.init_oracle_client()
        except Exception:
            pass
        return oracledb.connect(
            user=ORACLE_CONFIG["user"],
            password=ORACLE_CONFIG["password"],
            dsn=f"{ORACLE_CONFIG['host']}:{ORACLE_CONFIG['port']}/{ORACLE_CONFIG['service_name']}",
        )
    except Exception as exc:
        logger.error("Failed to connect to Oracle: %s", exc)
        raise

def _validation_error_message(exc: ValidationError) -> str:
    """Render a Pydantic ValidationError as a short, human-readable message."""
    errors = exc.errors()
    if not errors:
        return "invalid request"
    first = errors[0]
    loc = ".".join(str(part) for part in first.get("loc", []))
    msg = str(first.get("msg", "invalid value"))
    return f"{loc}: {msg}" if loc else msg

@router.post("/feedback")
async def submit_feedback(request: Request):
    """Upsert a chat feedback row keyed by (username, message_id)."""
    # ── Parse JSON body ────────────────────────────────────────────────────
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "invalid json"},
        )
    if not isinstance(body, dict):
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "invalid json"},
        )

    # ── Pydantic validation (review literal + field types) ─────────────────
    try:
        payload = FeedbackRequest.model_validate(body)
    except ValidationError as exc:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": _validation_error_message(exc)},
        )

    # ── Additional validation (non-empty after trim) ───────────────────────
    username = payload.username.strip()
    message_id = payload.message_id.strip()
    if not username:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "username must not be empty"},
        )
    if not message_id:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "message_id must not be empty"},
        )

    feedback_text = payload.feedback_text
    if feedback_text is not None and len(feedback_text) > _FEEDBACK_TEXT_MAX_LEN:
        feedback_text = feedback_text[:_FEEDBACK_TEXT_MAX_LEN]

    # ── Persist (MERGE upsert) ─────────────────────────────────────────────
    connection = None
    cursor = None
    try:
        connection = _get_oracle_connection()
        cursor = connection.cursor()

        # Pre-check: does a row already exist for (username, message_id)?
        cursor.execute(
            "SELECT feedback_id FROM feedback "
            "WHERE username = :1 AND message_id = :2",
            (username, message_id),
        )
        existing = cursor.fetchone()
        action = "updated" if existing else "created"

        # Upsert. DB defaults fill feedback_id, created_at, modified_at,
        # processing_status on insert; modified_at is bumped explicitly on update.
        cursor.execute(
            """
            MERGE INTO feedback
            USING (SELECT :username AS username, :message_id AS message_id FROM DUAL)
            ON (feedback.username = :username AND feedback.message_id = :message_id)
            WHEN MATCHED THEN
                UPDATE SET review = :review, feedback_text = :feedback_text, modified_at = SYSTIMESTAMP
            WHEN NOT MATCHED THEN
                INSERT (username, message_id, review, feedback_text)
                VALUES (:username, :message_id, :review, :feedback_text)
            """,
            {
                "username": username,
                "message_id": message_id,
                "review": payload.review,
                "feedback_text": feedback_text,
            },
        )
        connection.commit()

        # Fetch the (possibly new) feedback_id to return to the client.
        cursor.execute(
            "SELECT feedback_id FROM feedback "
            "WHERE username = :1 AND message_id = :2",
            (username, message_id),
        )
        row = cursor.fetchone()
        feedback_id = row[0] if row else None

        message = "Feedback updated" if action == "updated" else "Feedback saved"
        logger.info(
            "feedback upserted: action=%s username=%s message_id=%s feedback_id=%s",
            action, username, message_id, feedback_id,
        )
        return JSONResponse(
            status_code=200,
            content={
                "success": True,
                "message": message,
                "feedback_id": feedback_id,
                "action": action,
            },
        )
    except Exception as exc:
        # Log the full error server-side; never leak raw Oracle text to the client.
        logger.error("feedback upsert failed: %s", exc, exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": "Failed to save feedback. Please try again."},
        )
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
