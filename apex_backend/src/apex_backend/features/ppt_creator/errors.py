"""
PPT Creator custom exceptions.

This module defines custom exception classes for the PPT Creator feature.
"""

class PptError(Exception):
    """Base exception for PPT Creator errors."""
    def __init__(self, message: str, code: str = "PPT_ERROR"):
        super().__init__(message)
        self.message = message
        self.code = code

class PptValidationError(PptError):
    """Validation error in PPT generation."""
    def __init__(self, message: str, details: list = None):
        super().__init__(message, "PPT_VALIDATION_FAILED")
        self.details = details or []

class PptTemplateMismatchError(PptError):
    """Template and manifest mismatch error."""
    def __init__(self, message: str, template_path: str, manifest_path: str):
        super().__init__(message, "PPT_TEMPLATE_MISMATCH")
        self.template_path = template_path
        self.manifest_path = manifest_path

class PptDisabledError(PptError):
    """PPT Creator feature is disabled."""
    def __init__(self):
        super().__init__("PPT Creator feature is disabled", "PPT_DISABLED")

class PptUploadRejectedError(PptError):
    """Upload validation rejected."""
    def __init__(self, message: str, reason: str):
        super().__init__(message, "PPT_UPLOAD_REJECTED")
        self.reason = reason

class PptLlmError(PptError):
    """LLM-related error."""
    def __init__(self, message: str, code: str = "PPT_LLM_ERROR"):
        super().__init__(message, code)

class PptLlmUnavailableError(PptLlmError):
    """LLM service unavailable."""
    def __init__(self, message: str):
        super().__init__(message, "PPT_LLM_UNAVAILABLE")

class PptLlmBadOutputError(PptLlmError):
    """LLM output parsing failed."""
    def __init__(self, message: str, raw_output: str = None):
        super().__init__(message, "PPT_LLM_BAD_OUTPUT")
        self.raw_output = raw_output

class PptRenderError(PptError):
    """Rendering error."""
    def __init__(self, message: str):
        super().__init__(message, "PPT_RENDER_FAILED")

class PptQaSkippedError(PptError):
    """QA was skipped due to configuration or errors."""
    def __init__(self, message: str, reason: str):
        super().__init__(message, "PPT_QA_SKIPPED")
        self.reason = reason

class PptJobExpiredError(PptError):
    """Job has expired."""
    def __init__(self, job_id: str):
        super().__init__(f"Job {job_id} has expired", "PPT_JOB_EXPIRED")
        self.job_id = job_id

class PptForbiddenError(PptError):
    """Access forbidden."""
    def __init__(self, message: str):
        super().__init__(message, "PPT_FORBIDDEN")