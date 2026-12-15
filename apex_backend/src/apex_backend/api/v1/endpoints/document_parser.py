"""Document Parser: thin proxy to the external OCR service (OCR IT).

The OCR service runs on its own server; its base URL comes from ``OCR_SERVICE_URL`` (llm.env).
This router only forwards requests to it. No OCR code lives in APEX.

    POST /document-parser/process                          -> POST {OCR}/process          (multipart or JSON, as sent)
    GET  /document-parser/limits                           -> GET  {OCR}/health           (upload / page limits only)
    GET  /document-parser/jobs/{job_id}                    -> GET  {OCR}/jobs/{job_id}
    GET  /document-parser/jobs/{job_id}/result             -> GET  {OCR}/jobs/{job_id}/result
    GET  /document-parser/jobs/{job_id}/document/{fmt}     -> GET  {OCR}/jobs/{job_id}/document.{fmt}
    GET  /document-parser/jobs/{job_id}/pages/{n}/image    -> GET  {OCR}/jobs/{job_id}/pages/{n}/image

The OCR service's status codes and JSON bodies are passed through unchanged (202 / 200 / 400 / 404 / 500).
Only job ids, formats and page numbers in the shape the service uses are forwarded.
"""

from __future__ import annotations

import asyncio
import os
import re
from typing import Optional
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from apex_backend.core.logging.structured_logging import get_logger

logger = get_logger("apex.document_parser")
router = APIRouter(prefix="/document-parser", tags=["document-parser"])

_JOB_ID = re.compile(r"^[A-Za-z0-9]{1,64}$")
_FORMATS = {"md", "html", "txt", "json"}
_LINE_SPEC = re.compile(r"^[0-9,\- ]{0,200}$")

# Upload of a large file can take a while; status calls are quick.
_SUBMIT_TIMEOUT = httpx.Timeout(300.0, connect=10.0)
_READ_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
_DEFAULT_LIMITS = {"max_upload_mb": 100, "max_pages": 900}


def _service_url() -> Optional[str]:
    raw = (os.environ.get("OCR_SERVICE_URL") or "").strip().strip("'\"").strip().rstrip("/")
    if raw and not re.match(r"^https?://", raw, re.I):
        raw = "http://" + raw  # "ocr-server:8100" written without a scheme
    return raw or None


def _error(status: int, message: str) -> JSONResponse:
    # Same shape as the OCR service's own errors: {"detail": "..."}
    return JSONResponse(status_code=status, content={"detail": message})


def _not_configured() -> JSONResponse:
    return _error(503, "The document parser is not configured (OCR_SERVICE_URL is not set).")


def _unreachable(exc: Exception) -> JSONResponse:
    logger.warning("document parser: OCR service unreachable: %s", exc)
    if isinstance(exc, httpx.TimeoutException):
        return _error(504, "The document parser service did not respond in time. Please try again.")
    return _error(502, "The document parser service could not be reached. Please try again later.")


def _passthrough(resp: httpx.Response) -> Response:
    """Return the OCR service's response as-is (status, body, content type)."""
    headers = {}
    for name in ("content-disposition", "x-highlighted-lines", "x-cited-lines"):
        if name in resp.headers:
            headers[name] = resp.headers[name]
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type", "application/json"),
        headers=headers,
    )


async def _get(path: str, params: Optional[dict] = None) -> Response:
    base = _service_url()
    if not base:
        return _not_configured()
    try:
        async with httpx.AsyncClient(timeout=_READ_TIMEOUT) as client:
            resp = await client.get(base + path, params=params)
    except httpx.HTTPError as exc:
        return _unreachable(exc)
    return _passthrough(resp)


def _log_use(request: Request) -> None:
    """Usage report (same feature name the old Image Summary used). Never breaks the request."""
    try:
        from apex_backend.core.audit.database_audit import log_feature_access

        auth = request.headers.get("authorization") or ""
        token = auth.split(None, 1)[1].strip() if auth.lower().startswith("bearer ") else ""
        user = (request.headers.get("x-login-id") or "").strip() or token
        if user:
            log_feature_access(user_id=user, feature_name="OCR")
    except Exception as exc:  # noqa: BLE001
        logger.debug("document parser: usage log skipped: %s", exc)


@router.get("/limits")
async def limits():
    """Upload limits for the page's hint text. Falls back to the service defaults."""
    base = _service_url()
    if not base:
        return {"configured": False, **_DEFAULT_LIMITS}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            resp = await client.get(base + "/health")
        lim = (resp.json() or {}).get("limits") or {}
        return {
            "configured": True,
            "max_upload_mb": int(lim.get("max_upload_mb") or _DEFAULT_LIMITS["max_upload_mb"]),
            "max_pages": int(lim.get("max_pages") or _DEFAULT_LIMITS["max_pages"]),
        }
    except Exception:  # noqa: BLE001
        return {"configured": True, **_DEFAULT_LIMITS}


@router.post("/process")
async def process(request: Request):
    """Submit a document. The body (multipart upload or JSON with Base64) is forwarded unchanged.
    Always asynchronous: returns 202 + job_id (or 400 with the reason)."""
    base = _service_url()
    if not base:
        return _not_configured()
    content_type = request.headers.get("content-type") or ""
    if not (content_type.startswith("multipart/form-data") or content_type.startswith("application/json")):
        return _error(400, "send multipart/form-data (file upload) or application/json (Base64)")
    body = await request.body()
    if not body:
        return _error(400, "an attachment is required")
    try:
        async with httpx.AsyncClient(timeout=_SUBMIT_TIMEOUT) as client:
            resp = await client.post(base + "/process", content=body, headers={"Content-Type": content_type})
    except httpx.HTTPError as exc:
        return _unreachable(exc)
    if resp.status_code == 202:
        asyncio.get_running_loop().run_in_executor(None, _log_use, request)
    return _passthrough(resp)


@router.get("/jobs/{job_id}")
async def job_status(job_id: str):
    if not _JOB_ID.match(job_id):
        return _error(404, "job not found")
    return await _get(f"/jobs/{job_id}")


@router.get("/jobs/{job_id}/result")
async def job_result(job_id: str):
    if not _JOB_ID.match(job_id):
        return _error(404, "job not found")
    return await _get(f"/jobs/{job_id}/result")


def _content_disposition(file_name: str, fmt: str) -> str:
    """attachment header that is safe for any file name (Hindi, quotes, ...): ASCII fallback + RFC 5987 UTF-8."""
    stem = (file_name or "").rsplit(".", 1)[0].strip() or "document"
    stem = re.sub(r'[\x00-\x1f\x7f/\\"]+', "_", stem)[:120] or "document"
    ascii_stem = re.sub(r"[^A-Za-z0-9._\- ]+", "_", stem).strip(" _") or "document"
    return f"attachment; filename=\"{ascii_stem}.{fmt}\"; filename*=UTF-8''{quote(stem + '.' + fmt, safe='')}"


@router.get("/jobs/{job_id}/document/{fmt}")
async def job_document(job_id: str, fmt: str, download: bool = True):
    fmt = {"markdown": "md", "text": "txt"}.get(fmt, fmt)
    if not _JOB_ID.match(job_id) or fmt not in _FORMATS:
        return _error(404, "document not available")
    # Always fetched inline: the OCR service's own download header fails (HTTP 500) for non-Latin
    # file names, so the attachment header is written here instead.
    resp = await _get(f"/jobs/{job_id}/document.{fmt}", {"download": "false"})
    if not download or resp.status_code != 200:
        return resp
    file_name = ""
    base = _service_url()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0)) as client:
            st = await client.get(f"{base}/jobs/{job_id}")
        if st.status_code == 200:
            file_name = str((st.json() or {}).get("file_name") or "")
    except Exception:  # noqa: BLE001  (the name is cosmetic; the document is still returned)
        pass
    resp.headers["content-disposition"] = _content_disposition(file_name, fmt)
    return resp


@router.get("/jobs/{job_id}/pages/{page}/image")
async def job_page_image(job_id: str, page: int, lines: str = ""):
    if not _JOB_ID.match(job_id) or page < 1:
        return _error(404, "page not available")
    if not _LINE_SPEC.match(lines or ""):
        return _error(400, "lines must look like 3-5,12")
    return await _get(f"/jobs/{job_id}/pages/{page}/image", {"lines": lines} if lines else None)
