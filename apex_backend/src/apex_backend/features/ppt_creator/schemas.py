"""
Pydantic schemas for PPT Creator.

This module defines the data models used throughout the PPT Creator feature,
including manifests, deck plans, and API response models.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, validator
from enum import Enum

class HealthResponse(BaseModel):
    """Health check response model."""
    enabled: bool
    version: str
    status: str

class MeetingMode(str, Enum):
    """Meeting generation modes."""
    GENERIC = "generic"
    SPECIFIC = "specific"

class PlaceholderKind(str, Enum):
    """Types of content placeholders in slides."""
    TEXT = "text"
    BULLETS = "bullets"
    TABLE = "table"
    IMAGE = "image"
    TWO_COLUMN = "two_column"
    CHART = "chart"
    KPI_CARDS = "kpi_cards"
    SECTION_DIVIDER = "section_divider"
    TEXT_WITH_CALLOUT = "text_with_callout"

class PlaceholderSpec(BaseModel):
    """Specification for a placeholder in a slide layout."""
    idx: int = Field(..., description="Placeholder index in the layout")
    kind: PlaceholderKind = Field(..., description="Type of content")
    max_chars: Optional[int] = Field(
        None, description="Maximum characters for text placeholders"
    )
    max_bullets: Optional[int] = Field(
        None, description="Maximum bullets for bullet lists"
    )
    max_words_per_bullet: Optional[int] = Field(
        None, description="Maximum words per bullet"
    )
    columns: Optional[List[str]] = Field(
        None, description="Column names for table placeholders"
    )
    max_rows: Optional[int] = Field(
        None, description="Maximum rows for table placeholders"
    )

class SlideSpec(BaseModel):
    """Specification for a slide in a meeting template."""
    id: str = Field(..., description="Unique slide identifier")
    layout: str = Field(..., description="Layout name from template")
    required: bool = Field(
        default=True, description="Whether this slide is required"
    )
    placeholders: Dict[str, PlaceholderSpec] = Field(
        default_factory=dict, description="Placeholder specifications"
    )
    allow_image: bool = Field(
        default=False, description="Whether images are allowed"
    )
    generic_boilerplate: Optional[Dict[str, Any]] = Field(
        None, description="Generic mode boilerplate content"
    )

class IntakeField(BaseModel):
    """Specification for an intake field in the intake form."""
    key: str = Field(..., description="Field key")
    label: str = Field(..., description="User-facing label")
    type: str = Field(..., description="Field type (text, textarea, etc.)")
    required: bool = Field(default=True, description="Whether field is required")
    max_chars: Optional[int] = Field(
        None, description="Maximum characters for text fields"
    )

class ValidationRules(BaseModel):
    """Validation rules for a meeting template."""
    min_slides: int = Field(
        default=6, description="Minimum number of slides"
    )
    max_slides: int = Field(
        default=25, description="Maximum number of slides"
    )
    forbid_unresolved_tbc_in_specific_mode: bool = Field(
        default=False,
        description="Block generation if TBCs remain in specific mode"
    )
    require_speaker_notes: bool = Field(
        default=True, description="Require speaker notes on slides"
    )
    number_consistency: bool = Field(
        default=True, description="Enforce number consistency across slides"
    )

class Manifest(BaseModel):
    """Meeting template manifest."""
    manifest_version: int = Field(
        default=1, description="Manifest schema version"
    )
    meeting_id: str = Field(..., description="Unique meeting identifier")
    title: str = Field(..., description="Meeting title")
    description: str = Field(..., description="Meeting description")
    template_file: str = Field(..., description="Template filename")
    template_version: str = Field(..., description="Template version")
    skill: str = Field(..., description="Skill folder name")
    classification_footer: str = Field(
        ..., description="Classification footer text"
    )
    modes: List[MeetingMode] = Field(
        default_factory=lambda: [MeetingMode.GENERIC, MeetingMode.SPECIFIC],
        description="Supported generation modes"
    )
    intake: Dict[str, List[IntakeField]] = Field(
        default_factory=dict,
        description="Intake form fields by mode"
    )
    slides: List[SlideSpec] = Field(
        ..., description="Slide specifications"
    )
    validation: ValidationRules = Field(
        default_factory=ValidationRules,
        description="Validation rules"
    )

    @validator("modes")
    def validate_modes(cls, modes: List[MeetingMode]) -> List[MeetingMode]:
        """Ensure at least one mode is supported."""
        if not modes:
            raise ValueError("At least one mode must be supported")
        return modes

class SlideContent(BaseModel):
    """Content for a single slide."""
    title: Optional[str] = Field(None, description="Slide title")
    body: Optional[List[Dict[str, Any]]] = Field(
        None, description="Body content (bullets, etc.)"
    )
    notes: Optional[str] = Field(None, description="Speaker notes")
    sources: Optional[List[str]] = Field(
        None, description="Source references"
    )
    tbc: Optional[List[str]] = Field(
        None, description="To-be-confirm items"
    )

class DeckPlan(BaseModel):
    """Complete deck plan generated by the planner."""
    plan_version: int = Field(default=1, description="Plan schema version")
    meeting_id: str = Field(..., description="Meeting identifier")
    mode: MeetingMode = Field(..., description="Generation mode")
    slides: List[Dict[str, Any]] = Field(..., description="Slide content")
    global_tbc: Optional[List[str]] = Field(
        None, description="Global to-be-confirm items"
    )
    assumptions: Optional[List[str]] = Field(
        None, description="Assumptions made during planning"
    )

    class Config:
        extra = "forbid"

class JobStatus(str, Enum):
    """Job status values."""
    CREATED = "CREATED"
    INTAKE_DONE = "INTAKE_DONE"
    OUTLINE_READY = "OUTLINE_READY"
    OUTLINE_CONFIRMED = "OUTLINE_CONFIRMED"
    GENERATING = "GENERATING"
    VALIDATING = "VALIDATING"
    QA = "QA"
    READY = "READY"
    FAILED = "FAILED"

class JobResponse(BaseModel):
    """Job status response."""
    id: str
    meeting_id: str
    mode: MeetingMode
    status: JobStatus
    stage: Optional[str] = None
    created_at: str
    updated_at: str
    expires_at: Optional[str] = None
    warnings: Optional[List[str]] = None
    error_code: Optional[str] = None
    error_detail: Optional[str] = None

class ErrorResponse(BaseModel):
    """Error response envelope."""
    error: Dict[str, Any] = Field(
        ...,
        description="Error details with code, message, and optional job_id"
    )