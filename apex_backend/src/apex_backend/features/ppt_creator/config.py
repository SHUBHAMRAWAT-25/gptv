"""
PPT Creator configuration settings.

This module defines the Pydantic settings class for the PPT Creator feature,
with environment variable validation and feature flag control.
"""

import os
from pathlib import Path
from typing import Optional

from pydantic import BaseSettings, Field, validator
from pydantic_settings import SettingsConfigDict

class PptSettings(BaseSettings):
    """
    Configuration settings for the PPT Creator feature.

    All settings are prefixed with PPT_ and are only validated when
    PPT_CREATOR_ENABLED=True to avoid startup errors when the feature is disabled.
    """

    model_config = SettingsConfigDict(
        env_prefix="PPT_",
        extra="ignore",
        env_file=".env",
        env_file_encoding="utf-8"
    )

    # Feature flag (default OFF)
    creator_enabled: bool = Field(
        default=False,
        description="Enable the PPT Creator feature"
    )

    # Allowed roles (comma-separated)
    allowed_roles: str = Field(
        default="ai_coe,architecture,governance",
        description="Comma-separated list of RBAC roles allowed to use PPT Creator"
    )

    # LLM Configuration
    llm_base_url: str = Field(
        default="http://qwen-vllm.apex.internal:8000/v1",
        description="Base URL for the on-prem Qwen LLM endpoint"
    )

    llm_api_key: str = Field(
        default="",
        description="API key for LLM authentication (blank if unauthenticated)"
    )

    llm_model: str = Field(
        default="Qwen3-Next-80B-A3B-Instruct",
        description="LLM model name"
    )

    llm_vision_model: Optional[str] = Field(
        default=None,
        description="Optional vision model for QA (e.g., on-prem Qwen-VL)"
    )

    llm_temperature: float = Field(
        default=0.2,
        ge=0.0,
        le=2.0,
        description="LLM temperature parameter"
    )

    llm_top_p: float = Field(
        default=0.8,
        ge=0.0,
        le=1.0,
        description="LLM top_p parameter"
    )

    llm_max_tokens: int = Field(
        default=8192,
        ge=1024,
        le=32768,
        description="Maximum tokens for LLM responses"
    )

    llm_timeout_s: int = Field(
        default=180,
        ge=30,
        le=600,
        description="LLM request timeout in seconds"
    )

    llm_max_retries: int = Field(
        default=2,
        ge=0,
        le=5,
        description="Maximum retry attempts for LLM requests"
    )

    llm_json_mode: str = Field(
        default="guided_json",
        description="JSON mode for LLM (guided_json | json_object | prompt_only)"
    )

    llm_strip_think: bool = Field(
        default=True,
        description="Strip <think>...</think> blocks from LLM output"
    )

    # Planner Configuration
    planner_max_input_tokens: int = Field(
        default=24000,
        ge=8192,
        le=100000,
        description="Maximum input tokens for planner"
    )

    planner_auto_repair_retries: int = Field(
        default=1,
        ge=0,
        le=3,
        description="Automatic repair retries for planner validation failures"
    )

    # Path Configuration
    templates_dir: str = Field(
        default="/opt/apex/ppt/templates",
        description="Directory containing PPTX templates"
    )

    manifests_dir: str = Field(
        default="/opt/apex/ppt/manifests",
        description="Directory containing YAML manifests"
    )

    skills_dir: str = Field(
        default="/opt/apex/ppt/skills",
        description="Directory containing skill instruction files"
    )

    assets_dir: str = Field(
        default="/opt/apex/ppt/assets",
        description="Directory for allow-listed assets (logos, icons)"
    )

    upload_dir: str = Field(
        default="/var/apex/ppt/uploads",
        description="Directory for user uploads"
    )

    output_dir: str = Field(
        default="/var/apex/ppt/output",
        description="Directory for generated PPTX outputs"
    )

    tmp_dir: str = Field(
        default="/var/apex/ppt/tmp",
        description="Temporary directory for rendering"
    )

    # Limits
    max_upload_mb: int = Field(
        default=25,
        ge=1,
        le=100,
        description="Maximum upload size in MB"
    )

    max_upload_files: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of uploads per job"
    )

    allowed_upload_ext: str = Field(
        default="pdf,docx,pptx,xlsx,txt,md",
        description="Comma-separated list of allowed upload extensions"
    )

    max_extract_chars: int = Field(
        default=400000,
        ge=10000,
        le=2000000,
        description="Maximum characters to extract from documents"
    )

    max_pdf_pages: int = Field(
        default=300,
        ge=10,
        le=1000,
        description="Maximum pages in PDF uploads"
    )

    max_slides: int = Field(
        default=40,
        ge=5,
        le=100,
        description="Maximum slides in generated deck"
    )

    job_ttl_hours: int = Field(
        default=72,
        ge=1,
        le=720,
        description="Job time-to-live in hours"
    )

    max_concurrent_jobs: int = Field(
        default=4,
        ge=1,
        le=20,
        description="Maximum concurrent jobs"
    )

    max_jobs_per_user_per_day: int = Field(
        default=30,
        ge=1,
        le=100,
        description="Maximum jobs per user per day"
    )

    # Rendering / QA
    qa_render_enabled: bool = Field(
        default=True,
        description="Enable QA rendering with LibreOffice"
    )

    qa_vision_enabled: bool = Field(
        default=False,
        description="Enable vision model for QA"
    )

    render_timeout_s: int = Field(
        default=120,
        ge=30,
        le=600,
        description="Rendering timeout in seconds"
    )

    soffice_bin: str = Field(
        default="/usr/bin/soffice",
        description="Path to LibreOffice soffice binary"
    )

    pdftoppm_bin: str = Field(
        default="/usr/bin/pdftoppm",
        description="Path to pdftoppm binary"
    )

    qa_dpi: int = Field(
        default=110,
        ge=72,
        le=300,
        description="DPI for QA thumbnails"
    )

    # Job execution
    job_backend: str = Field(
        default="inprocess",
        description="Job backend (inprocess | existing_queue)"
    )

    auto_retry_on_validation_fail: int = Field(
        default=1,
        ge=0,
        le=3,
        description="Auto-retry on validation failure"
    )

    # Audit / logging
    audit_enabled: bool = Field(
        default=True,
        description="Enable audit logging"
    )

    log_level: str = Field(
        default="INFO",
        description="Logging level"
    )

    log_prompts: bool = Field(
        default=False,
        description="Log LLM prompts (false in production)"
    )

    # Security
    allow_external_network: bool = Field(
        default=False,
        description="Allow external network calls (must stay false)"
    )

    admin_reload_enabled: bool = Field(
        default=True,
        description="Enable admin config reload endpoint"
    )

    @validator("allowed_upload_ext")
    def validate_allowed_ext(cls, value: str) -> str:
        """Ensure no macro-enabled formats are allowed."""
        forbidden = ["pptm", "docm", "xlsm"]
        ext_list = [ext.strip() for ext in value.split(",")]
        for ext in ext_list:
            if ext.lower() in forbidden:
                raise ValueError(f"Forbidden extension in allowed_upload_ext: {ext}")
        return value

    @validator("llm_json_mode")
    def validate_json_mode(cls, value: str) -> str:
        """Validate JSON mode values."""
        valid_modes = ["guided_json", "json_object", "prompt_only"]
        if value not in valid_modes:
            raise ValueError(f"llm_json_mode must be one of {valid_modes}")
        return value

    @validator("job_backend")
    def validate_job_backend(cls, value: str) -> str:
        """Validate job backend values."""
        valid_backends = ["inprocess", "existing_queue"]
        if value not in valid_backends:
            raise ValueError(f"job_backend must be one of {valid_backends}")
        return value

    def validate_when_enabled(self) -> "PptSettings":
        """
        Validate paths and settings when feature is enabled.

        This validator only runs when creator_enabled=True.
        """
        if not self.creator_enabled:
            return self

        # Validate that allow_external_network is False
        if self.allow_external_network:
            raise ValueError("PPT_ALLOW_EXTERNAL_NETWORK must be false for security")

        # Validate LLM base URL is internal
        if not self.llm_base_url.startswith(("http://", "https://")):
            raise ValueError("PPT_LLM_BASE_URL must be a valid HTTP(S) URL")

        # Validate paths exist and are writable (when enabled)
        paths_to_check = [
            self.templates_dir,
            self.manifests_dir,
            self.skills_dir,
            self.assets_dir,
            self.upload_dir,
            self.output_dir,
            self.tmp_dir,
        ]

        for path_str in paths_to_check:
            path = Path(path_str)
            if not path.exists():
                raise ValueError(f"PPT directory does not exist: {path_str}")
            if not os.access(path, os.W_OK):
                raise ValueError(f"PPT directory not writable: {path_str}")

        return self

def get_ppt_settings() -> PptSettings:
    """
    Get the PPT Creator settings with validation.

    Returns:
        PptSettings: Validated settings instance
    """
    settings = PptSettings()
    settings.validate_when_enabled()
    return settings