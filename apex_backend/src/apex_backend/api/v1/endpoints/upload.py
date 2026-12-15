"""POST /infra/uploadfile — file upload endpoint with input validation.

Validation layers (in order):
  1. File size   — reject > MAX_UPLOAD_BYTES (env var, default 100 MB)
  2. Zero-byte   — reject empty files immediately
  3. Magic bytes — verify file content matches the declared extension
  4. Parse error — wrap add_file(); return 400 if parsing fails

Multipart forms may send ``file`` or ``uploaded_file``. Metadata may appear as form
fields and/or query params (``login_id`` / legacy ``user_id``, ``session_id``, ``usecase``).
"""

import hashlib
import logging
import os
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from apex_backend.core.audit.audit_log import record_audit_upload
from apex_backend.infrastructure.session_manager import session_manager
from apex_backend.core.logging.structured_logging import get_logger, request_id_var

from apex_backend.libs.file_parsers import eml_bytes_parse_as_mail, normalize_eml_bytes

logger = get_logger("apex.upload")
router = APIRouter()

_VALID_ID_RE = re.compile(r'^[\w@.\-\\/]{1,256}$')

# ── Configurable size cap ─────────────────────────────────────────────────────
MAX_UPLOAD_BYTES: int = int(os.environ.get("MAX_UPLOAD_BYTES", str(500 * 1024 * 1024)))  # 500 MB

# ── Magic bytes per format ────────────────────────────────────────────────────
_MAGIC: dict[str, list[bytes]] = {
    ".pdf":  [b"%PDF"],
    ".xlsx": [b"PK\x03\x04"],
    ".xlsm": [b"PK\x03\x04"],
    ".docx": [b"PK\x03\x04"],
    ".pptx": [b"PK\x03\x04"],
    ".xls":  [b"\xd0\xcf\x11\xe0"],
    ".doc":  [b"\xd0\xcf\x11\xe0"],
    ".eml": [
        b"From ",
        b"Return-Path:",
        b"Received:",
        b"MIME-Version:",
        b"From:",
        b"Date:",
        b"Subject:",
        b"Delivered-To:",
        b"DKIM-Signature:",
        b"Authentication-Results:",
        b"Received-SPF:",
        b"ARC-Seal:",
        b"To:",
        b"Cc:",
        b"Content-Type:",
        b"Message-ID:",
        b"Message-Id:",
        b"Thread-Topic:",
        b"X-Mailer:",
        b"X-Original-From:",
        b"X-Envelope-From:",
        b"X-Google-Smtp-Source:",
    ],
}

_TEXT_EXTENSIONS = {
    ".csv", ".txt", ".md", ".json", ".yaml", ".yml", ".xml",
    ".html", ".htm", ".js", ".ts", ".py", ".java", ".sql",
    ".sh", ".bat", ".go", ".rs", ".rb", ".php", ".c", ".cpp",
    ".h", ".cs", ".jsx", ".tsx", ".scss", ".css", ".properties",
    ".cfg", ".ini", ".jsp", ".jspf", ".msg",
}


def _friendly_size(n: int) -> str:
    if n >= 1024 ** 2:
        return f"{n / (1024**2):.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} bytes"


def _validate_magic(ext: str, data: bytes) -> str | None:
    if ext not in _MAGIC:
        return None
    candidates = _MAGIC[ext]
    probe = normalize_eml_bytes(data) if ext == ".eml" else data

    if ext == ".pdf":
        # More flexible PDF validation
        if not probe:
            return f"File content does not match the '{ext}' format."

        # Check for PDF magic bytes anywhere in the first 1024 bytes
        # Some PDFs have the %PDF marker not at the very start
        if b"%PDF" in probe[:1024]:
            return None

        # Also check for common PDF variations
        if probe.startswith(b"%!PS-Adobe") or probe.startswith(b"%!PDF"):
            return None

        return f"File content does not match the '{ext}' format. Expected PDF content."

    if ext != ".eml":
        if not probe:
            return (
                f"File content does not match the '{ext}' format. "
                "Please check that you are uploading the correct file."
            )
        if any(probe.startswith(magic) for magic in candidates):
            return None
        expected = " or ".join(repr(m[:6]) for m in candidates)
        return (
            f"File content does not match the '{ext}' format. "
            f"Expected file to begin with {expected}. "
            "Please check that you are uploading the correct file."
        )

    # --- .eml (prefix list + RFC 822 parser fallback; UTF-8 / UTF-16 normalized) ---
    if probe and any(probe.startswith(magic) for magic in candidates):
        return None
    if eml_bytes_parse_as_mail(data):
        return None
    if not probe:
        expected = " or ".join(repr(m[:6]) for m in candidates[:8])
        return (
            f"File content does not match the '{ext}' format. "
            f"Expected RFC 822 headers or known prefix (examples: {expected}, …). "
            "Please check that you are uploading a real exported email."
        )
    expected = " or ".join(repr(m[:6]) for m in candidates[:8])
    return (
        f"File content does not match the '{ext}' format. "
        f"Expected known header prefix such as {expected}, … "
        "(after UTF-8/UTF-16 BOM and leading blank lines), "
        "or a valid RFC 822 message. "
        "Please check that you are uploading a real exported email."
    )


async def _handle_upload(request: Request) -> dict:
    req_id = request_id_var.get(None) or "-"
    form = await request.form()
    qp = request.query_params

    file_obj = form.get("uploaded_file") or form.get("file")
    if file_obj is None or not hasattr(file_obj, "read"):
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "type": "missing",
                    "loc": ["body", "uploaded_file"],
                    "msg": "Field required",
                    "input": None,
                }
            ],
        )

    login_raw = (
        form.get("login_id")
        or qp.get("login_id")
        or qp.get("user_id")
    )
    if login_raw is None or (isinstance(login_raw, str) and not login_raw.strip()):
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "type": "missing",
                    "loc": ["body", "login_id"],
                    "msg": "Field required",
                    "input": login_raw,
                }
            ],
        )
    login_id = str(login_raw).strip()

    session_raw = form.get("session_id") or qp.get("session_id")
    session_id = (
        str(session_raw).strip()
        if session_raw is not None and str(session_raw).strip()
        else "00000000-0000-0000-0000-000000000000"
    )

    usecase_val = (
        form.get("usecase")
        or form.get("usecase_id")
        or qp.get("usecase_id")
        or qp.get("usecase")
        or "conversation"
    )
    usecase_id = str(usecase_val).strip() or "conversation"

    filename_override = form.get("filename") or qp.get("filename")
    actual_filename = str(filename_override or getattr(file_obj, "filename", None) or "unknown")
    ext = os.path.splitext(actual_filename)[1].lower()

    if not _VALID_ID_RE.match(login_id):
        return JSONResponse(status_code=400, content={
            "success": False,
            "error_code": "INVALID_LOGIN_ID",
            "message": "login_id is missing or contains invalid characters.",
            "request_id": req_id,
        })

    if not session_id:
        return JSONResponse(status_code=400, content={
            "success": False,
            "error_code": "INVALID_SESSION_ID",
            "message": "session_id is required.",
            "request_id": req_id,
        })

    data = await file_obj.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        logger.warning(
            "[upload] REJECTED oversized file=%r login=%s size>%s req_id=%s",
            actual_filename, login_id, _friendly_size(MAX_UPLOAD_BYTES), req_id,
        )
        raise HTTPException(
            status_code=400,
            detail=(
                f"File is too large. Maximum allowed size is {_friendly_size(MAX_UPLOAD_BYTES)}. "
                "Please upload a smaller file or split it into parts."
            ),
        )

    if len(data) == 0:
        logger.warning("[upload] REJECTED zero-byte file=%r login=%s", actual_filename, login_id)
        raise HTTPException(
            status_code=400,
            detail="Empty file uploaded (0 bytes). Please choose a non-empty file and try again.",
        )

    if ext not in _TEXT_EXTENSIONS:
        magic_error = _validate_magic(ext, data)
        if magic_error:
            logger.warning(
                "[upload] REJECTED magic mismatch file=%r ext=%s login=%s",
                actual_filename, ext, login_id,
            )
            # Log more details for debugging
            logger.debug(
                "[upload] File details: size=%s, first_bytes=%r",
                len(data), data[:50]
            )
            raise HTTPException(status_code=400, detail=magic_error)

    session = session_manager.get_or_create(login_id, session_id)
    with session.lock:
        try:
            session.store.add_file(actual_filename, data)
            detected_ext = ext
        except Exception as e:
            logger.warning(
                "[upload] REJECTED parse error file=%r ext=%s login=%s err=%s",
                actual_filename, ext, login_id, e,
            )
            # Log more details for debugging
            logger.debug(
                "[upload] Parse error details: file_size=%s, error_type=%s",
                len(data), type(e).__name__
            )
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Your file could not be read as a valid '{ext}' document. "
                    f"It may be corrupted or password-protected. "
                    f"Detail: {e}"
                ),
            )
        session_manager.invalidate_tool_cache(login_id, session_id)

    try:
        record_audit_upload(login_id, usecase_id)
    except Exception:
        pass

    file_hash = hashlib.md5(data).hexdigest()[:8]
    logger.info(
        "[upload] OK file=%r ext=%s size=%s hash=%s session=%s req_id=%s",
        actual_filename, ext, _friendly_size(len(data)), file_hash, session_id, req_id,
    )
    return {
        "message": "File uploaded successfully",
        "id": actual_filename,
        "filename": actual_filename,
        "file_type": detected_ext,
        "size": len(data),
        "store_summary": session.store.summary(),
    }


@router.post("/infra/uploadfile")
@router.post("/infra/uploadfile/")
async def upload_file(request: Request):
    """Accept multipart uploads; field name ``file`` or ``uploaded_file``."""
    result = await _handle_upload(request)
    if isinstance(result, JSONResponse):
        return result
    return result
