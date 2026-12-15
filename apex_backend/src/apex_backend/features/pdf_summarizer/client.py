"""
Client for the external PDF Summarizer service.

Flow (see APEX_INTEGRATION.md): ``POST /summarize`` -> ``job_id`` -> poll ``GET /jobs/{job_id}``
until the job finishes -> read ``result.summary_markdown``.

Every ``SummarizerError`` message is safe to show to the end user. Technical details
(job ``error`` / ``warnings``) are logged, never shown.

The client is synchronous on purpose: chat turns run in a worker thread (``_run_agent_thread``)
and agent tools are synchronous too.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import httpx

from apex_backend.core.logging.structured_logging import get_logger

from .config import PdfSummarizerSettings, get_pdf_summarizer_settings

logger = get_logger("apex.pdf_summarizer")

UNAVAILABLE_MESSAGE = "PDF summary service is unavailable, please try later."
GENERIC_FAILURE_MESSAGE = "The document could not be summarized. Please try again."
EXPIRED_MESSAGE = "The summary is no longer available. Please upload the PDF again."
TOO_SLOW_MESSAGE = "Summarizing is taking too long. Please try again later."

FINISHED_OK = frozenset({"completed", "completed_with_warnings", "completed_with_gaps"})

STAGE_LABELS: Dict[str, str] = {
    "queued": "Waiting in queue",
    "starting": "Starting",
    "parse": "Reading the PDF",
    "profile": "Understanding the document",
    "extract": "Extracting facts",
    "verify": "Verifying facts",
    "audit": "Checking coverage",
    "write": "Writing the summary",
    "done": "Done",
}


class SummarizerError(Exception):
    """The message is safe to show to the end user."""


class SummarizerUnavailable(SummarizerError):
    """Service switched off, not configured, unreachable or erroring (5xx)."""

    def __init__(self, message: str = UNAVAILABLE_MESSAGE):
        super().__init__(message)


@dataclass
class PdfSummary:
    """What Apex keeps of a finished job (the service deletes it 10 minutes after finishing)."""

    job_id: str
    status: str
    file_name: str
    title: str
    markdown: str
    page_count: Optional[int] = None
    doc_type: Optional[str] = None
    facts: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "file_name": self.file_name,
            "title": self.title,
            "markdown": self.markdown,
            "page_count": self.page_count,
            "doc_type": self.doc_type,
            "facts": self.facts,
        }


StageCallback = Callable[[str, str], None]  # (stage, user-facing label)


def is_available(settings: Optional[PdfSummarizerSettings] = None) -> bool:
    """True when the feature flag is on and a base URL is configured (no network call)."""
    return (settings or get_pdf_summarizer_settings()).configured


def _detail(resp: httpx.Response, fallback: str) -> str:
    try:
        detail = resp.json().get("detail")
    except Exception:
        detail = None
    return detail if isinstance(detail, str) and detail.strip() else fallback


def _upload_name(file_name: str) -> str:
    name = (file_name or "").strip() or "document.pdf"
    # The service rejects names that do not end in .pdf.
    return name if name.lower().endswith(".pdf") else f"{name}.pdf"


def summarize_pdf(
    pdf_bytes: bytes,
    file_name: str,
    on_stage: Optional[StageCallback] = None,
    settings: Optional[PdfSummarizerSettings] = None,
) -> PdfSummary:
    """Upload one PDF, wait for the summary and return it.

    Raises ``SummarizerUnavailable`` when the service is off/unreachable, and
    ``SummarizerError`` (user-safe message) for every other failure.
    """
    s = settings or get_pdf_summarizer_settings()
    if not s.configured:
        logger.info("[pdf_summarizer] disabled or PDF_SUMMARIZER_BASE_URL not set")
        raise SummarizerUnavailable()
    if not pdf_bytes:
        raise SummarizerError("Empty file.")
    if len(pdf_bytes) > s.max_upload_mb * 1024 * 1024:
        raise SummarizerError(f"PDF is larger than the {s.max_upload_mb:g} MB limit.")

    upload_name = _upload_name(file_name)
    timeout = httpx.Timeout(s.request_timeout_s, write=s.upload_timeout_s, read=s.upload_timeout_s)

    try:
        with httpx.Client(base_url=s.base_url, timeout=timeout) as client:
            # 1. Upload
            resp = client.post(
                "/summarize",
                files={"file": (upload_name, pdf_bytes, "application/pdf")},
            )
            if resp.status_code in (400, 413):
                raise SummarizerError(_detail(resp, "The PDF was rejected."))
            if resp.status_code >= 500:
                logger.warning("[pdf_summarizer] upload failed status=%s", resp.status_code)
                raise SummarizerUnavailable()
            if resp.status_code != 200:
                logger.warning(
                    "[pdf_summarizer] unexpected upload status=%s body=%s",
                    resp.status_code, resp.text[:500],
                )
                raise SummarizerError(GENERIC_FAILURE_MESSAGE)
            job_id = str(resp.json().get("job_id") or "")
            if not job_id:
                logger.warning("[pdf_summarizer] upload response without job_id: %s", resp.text[:500])
                raise SummarizerError(GENERIC_FAILURE_MESSAGE)
            logger.info("[pdf_summarizer] job created job_id=%s file=%r bytes=%s", job_id, upload_name, len(pdf_bytes))

            # 2. Poll
            last_stage: Optional[str] = None
            deadline = time.monotonic() + s.timeout_s
            while time.monotonic() < deadline:
                resp = client.get(f"/jobs/{job_id}", timeout=s.request_timeout_s)
                if resp.status_code in (404, 410):
                    logger.warning("[pdf_summarizer] job_id=%s gone status=%s", job_id, resp.status_code)
                    raise SummarizerError(EXPIRED_MESSAGE)
                if resp.status_code >= 500:
                    logger.warning("[pdf_summarizer] poll failed job_id=%s status=%s", job_id, resp.status_code)
                    raise SummarizerUnavailable()
                if resp.status_code != 200:
                    logger.warning("[pdf_summarizer] unexpected poll status=%s job_id=%s", resp.status_code, job_id)
                    raise SummarizerError(GENERIC_FAILURE_MESSAGE)

                job = resp.json()
                status = str(job.get("status") or "")

                if status in FINISHED_OK:
                    return _to_summary(job_id, status, job, upload_name)

                if status == "failed":
                    error = str(job.get("error") or "")
                    logger.warning("[pdf_summarizer] job_id=%s failed: %s", job_id, error[:2000])
                    if error.startswith("The service restarted"):
                        raise SummarizerError(error)
                    # A PDF with no readable text ends as failed; its Markdown explains why.
                    md = ((job.get("result") or {}).get("summary_markdown") or "").strip()
                    raise SummarizerError(md or GENERIC_FAILURE_MESSAGE)

                stage = str(job.get("stage") or status or "")
                if on_stage and stage and stage != last_stage:
                    last_stage = stage
                    try:
                        on_stage(stage, STAGE_LABELS.get(stage, "Working"))
                    except Exception:
                        logger.debug("[pdf_summarizer] on_stage callback failed", exc_info=True)
                time.sleep(s.poll_interval_s)

            logger.warning("[pdf_summarizer] job_id=%s gave up after %ss", job_id, s.timeout_s)
            raise SummarizerError(TOO_SLOW_MESSAGE)
    except SummarizerError:
        raise
    except (httpx.TransportError, httpx.TimeoutException) as exc:
        # Connection refused, DNS failure, read/write timeouts, ...
        logger.warning("[pdf_summarizer] service unreachable: %s: %s", type(exc).__name__, exc)
        raise SummarizerUnavailable() from exc
    except Exception as exc:
        logger.exception("[pdf_summarizer] unexpected client error: %s", exc)
        raise SummarizerError(GENERIC_FAILURE_MESSAGE) from exc


def _to_summary(job_id: str, status: str, job: Dict[str, Any], upload_name: str) -> PdfSummary:
    res = job.get("result") or {}
    warnings = job.get("warnings") or res.get("warnings") or []
    if warnings:
        # Internal diagnostics: log, don't show (the Markdown has its own Notes section).
        logger.info("[pdf_summarizer] job_id=%s status=%s warnings=%s", job_id, status, str(warnings)[:2000])
    markdown = str(res.get("summary_markdown") or "").strip()
    if not markdown:
        logger.warning("[pdf_summarizer] job_id=%s finished (%s) without summary_markdown", job_id, status)
        raise SummarizerError(GENERIC_FAILURE_MESSAGE)
    facts = res.get("verified_facts") or []
    return PdfSummary(
        job_id=job_id,
        status=status,
        file_name=str(res.get("file_name") or upload_name),
        title=str(res.get("document_title") or res.get("file_name") or upload_name),
        markdown=markdown,
        page_count=res.get("page_count"),
        doc_type=res.get("doc_type"),
        facts=facts if isinstance(facts, list) else [],
    )
