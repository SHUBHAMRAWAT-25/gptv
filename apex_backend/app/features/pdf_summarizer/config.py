"""
PDF Summarizer configuration.

The PDF Summarizer is an external service (hosted separately, not part of this codebase).
Apex only needs its base URL. All keys are prefixed ``PDF_SUMMARIZER_`` and are read from the
environment at call time, so values loaded by ``env_bootstrap`` (llm.env / APEX_ENV_FILE) apply
without import-order concerns.

See ``.env.example.pdf_summarizer`` for the full list.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_float(name: str, default: float, minimum: float) -> float:
    raw = os.environ.get(name)
    try:
        value = float(raw) if raw is not None and raw.strip() else default
    except ValueError:
        value = default
    return max(minimum, value)


@dataclass(frozen=True)
class PdfSummarizerSettings:
    enabled: bool
    base_url: str
    poll_interval_s: float
    timeout_s: float
    upload_timeout_s: float
    request_timeout_s: float
    max_upload_mb: float

    @property
    def configured(self) -> bool:
        """True when the feature is switched on and a service URL is set."""
        return self.enabled and bool(self.base_url)


def get_pdf_summarizer_settings() -> PdfSummarizerSettings:
    return PdfSummarizerSettings(
        enabled=_env_bool("PDF_SUMMARIZER_ENABLED", False),
        base_url=(os.environ.get("PDF_SUMMARIZER_BASE_URL") or "").strip().rstrip("/"),
        # Integration guide: poll every 3-5 s, give up after ~30 min,
        # ~5 min for the upload itself, ~30 s per poll request.
        poll_interval_s=_env_float("PDF_SUMMARIZER_POLL_INTERVAL_S", 4.0, 1.0),
        timeout_s=_env_float("PDF_SUMMARIZER_TIMEOUT_S", 1800.0, 30.0),
        upload_timeout_s=_env_float("PDF_SUMMARIZER_UPLOAD_TIMEOUT_S", 300.0, 10.0),
        request_timeout_s=_env_float("PDF_SUMMARIZER_REQUEST_TIMEOUT_S", 30.0, 5.0),
        max_upload_mb=_env_float("PDF_SUMMARIZER_MAX_UPLOAD_MB", 200.0, 1.0),
    )
