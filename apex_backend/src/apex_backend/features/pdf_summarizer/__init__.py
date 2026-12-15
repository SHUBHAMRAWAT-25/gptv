"""
PDF Summarizer integration (external service, configured via ``PDF_SUMMARIZER_*`` env vars).

Used by:
  * ``routes_chat`` — the "PDF Summary" bubble and explicit "summarize this PDF" chat requests.
  * ``universal_tools.pdf_summarize_document`` — when the agent decides to summarize a PDF.
"""

from .client import (
    GENERIC_FAILURE_MESSAGE,
    STAGE_LABELS,
    UNAVAILABLE_MESSAGE,
    PdfSummary,
    SummarizerError,
    SummarizerUnavailable,
    is_available,
    summarize_pdf,
)
from .config import PdfSummarizerSettings, get_pdf_summarizer_settings
from .intent import (
    attached_pdf_names,
    build_followup_context,
    is_explicit_summary_request,
    is_pdf_summary_hint,
    wants_pdf_summary,
)

__all__ = [
    "GENERIC_FAILURE_MESSAGE",
    "STAGE_LABELS",
    "UNAVAILABLE_MESSAGE",
    "PdfSummary",
    "PdfSummarizerSettings",
    "SummarizerError",
    "SummarizerUnavailable",
    "attached_pdf_names",
    "build_followup_context",
    "get_pdf_summarizer_settings",
    "is_available",
    "is_explicit_summary_request",
    "is_pdf_summary_hint",
    "summarize_pdf",
    "wants_pdf_summary",
]
