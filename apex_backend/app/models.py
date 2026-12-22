"""Pydantic models matching the TypeScript interfaces in apex-ashish copy."""

from typing import List, Literal, Optional
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator


class ContentKey(BaseModel):
    login_id: str
    session_id: str
    usecase: str
    filename: str


class Message(BaseModel):
    message_id: str
    text: str
    role: Optional[str] = None
    time_stamp: Optional[float] = None
    content_type: Optional[str] = None
    content_key: Optional[ContentKey] = None

class PptOptions(BaseModel):
    template: str = "auto"
    source_mode: Literal["documents", "none"] = "documents"
    force_new: bool = True
    # Wizard design customisation. Unknown values fall back to "auto".
    layout_bias: str = "auto"   # auto | consulting | narrative | data | minimal
    bg_style: str = "auto"      # auto | light | dark | brand | neon

    @model_validator(mode="after")
    def _validate_template(self):
        try:
            from app.features.ppt.apex_ppt.themes import all_theme_names
            valid_themes = set(all_theme_names())
        except Exception:
            valid_themes = {
                "nse_corporate", "nse_blue", "nse_dark_blue", "nse_professional",
                "mckinsey_blue", "bcg_green", "bain_red", "corporate_neutral", "startup_dark",
                "light_neutral", "dark_neutral", "nse_indigo",
            }
        tpl = (self.template or "").strip().lower().replace("-", "_").replace(" ", "_")
        if tpl == "auto" or tpl not in valid_themes:
            self.template = "auto"
        else:
            self.template = tpl
        bias = (self.layout_bias or "").strip().lower()
        self.layout_bias = bias if bias in ("auto", "consulting", "narrative", "data", "minimal") else "auto"
        bg = (self.bg_style or "").strip().lower()
        self.bg_style = bg if bg in ("auto", "light", "dark", "brand", "neon") else "auto"
        return self

class ChatInstruction(BaseModel):
    login_id: str
    # Upload / FileStore / stream ACL (JWT jti match) — may be a stable browser session id.
    session_id: str
    # Conversation thread: prefer frontend ``chat_id`` so "new chat" does not reuse the prior thread.
    # When omitted, defaults to ``session_id`` (see validator).
    thread_id: str = ""
    message: Message
    context: Optional[List[str]] = None
    hint: Optional[str] = None
    mode: Optional[str] = "chat"
    detailed: Optional[bool] = False
    tool_id: Optional[str] = None
    # NSE Helpdesk: restrict RAG to circulars for these department **display names** (e.g. "Surveillance") or "all".
    department_qa: Optional[List[str]] = None
    # NSE Helpdesk: explicit document category selector (e.g. "inspection").
    document_qa: Optional[List[str]] = None
    # Allowed schemas for RAG retrieval.
    qa_schemas: Optional[List[str]] = None
    # Temporary chat mode: when True, skip saving user prompts and LLM responses to Qdrant and Redis
    temporary_chat: Optional[bool] = False
    # Guided presentation wizard options
    ppt_options: Optional[PptOptions] = None
    # New conversation flag: when True, don't exclude current conversation from memory retrieval
    is_new_conversation: Optional[bool] = False

    @model_validator(mode="after")
    def _default_thread_id(self):
        if not (self.thread_id or "").strip():
            self.thread_id = self.session_id
        return self


class Conversation(BaseModel):
    converse_id: Optional[str] = None
    name: Optional[str] = None
    last_modified_time: Optional[float] = None
    login_id: Optional[str] = None
    session_id: Optional[str] = None
    tool_id: Optional[str] = None
    starred: Optional[bool] = None
    # When False, Redis keeps existing last_modified_time (sidebar "recent" order unchanged)
    bump_activity: bool = True


class SaveConversationBody(BaseModel):
    """Strict payload for POST /save-conversation (invalid / partial bodies → 422)."""

    converse_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    login_id: str = Field(..., min_length=1)
    session_id: str = Field(default="", max_length=256)
    title: Optional[str] = None
    last_modified_time: Optional[float] = None
    tool_id: Optional[str] = None
    bump_activity: bool = True
    starred: Optional[bool] = None

    model_config = ConfigDict(extra="ignore")


class StarConversationBody(BaseModel):
    """PATCH /conversations/{id} — toggle saved/starred without bumping recent order."""

    login_id: str = Field(..., min_length=1)
    starred: bool = Field(...)
    tool_id: Optional[str] = None

    model_config = ConfigDict(extra="ignore")


class PatchConversationBody(BaseModel):
    """PATCH /conversations/{id} — update saved flag and/or display name (no activity bump)."""

    login_id: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("login_id", "loginId"),
    )
    starred: Optional[bool] = None
    name: Optional[str] = Field(
        default=None,
        max_length=256,
        validation_alias=AliasChoices("name", "title"),
    )
    tool_id: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("tool_id", "toolId"),
    )

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class FrontendChatRequest(BaseModel):
    """Model matching what apex-ashish frontend sends via its Next.js route."""
    user: str = "default_user"
    tool_id: str = "chatbot"
    message: str
    # Must match upload query session_id so FileStore aligns with /infra/uploadfile
    session_id: Optional[str] = None
    chat_id: Optional[str] = None
    files: Optional[List[str]] = None
    action: Optional[str] = None
    metadata: Optional[dict] = None
    mode: Optional[str] = "chat"
    detailed: Optional[bool] = False
    temporary_chat: Optional[bool] = False
    is_new_conversation: Optional[bool] = False

# ── Diff API Models ──────────────────────────────────────────────────────────────
class DiffSegment(BaseModel):
    """Character-level segment in a modified line."""
    text: str
    status: str  # "equal", "insert", "delete"


class DiffLine(BaseModel):
    """Single line in the diff output."""
    line_type: str  # "unchanged", "added", "removed", "modified"
    original_text: Optional[str] = None
    original_line_num: Optional[int] = None
    original_segments: Optional[List[DiffSegment]] = None
    changed_text: Optional[str] = None
    changed_line_num: Optional[int] = None
    changed_segments: Optional[List[DiffSegment]] = None


class DiffStatistics(BaseModel):
    """Statistics about the diff result."""
    total_original: int
    total_changed: int
    added: int
    removed: int
    modified: int
    unchanged: int


class DiffRequest(BaseModel):
    """Request body for diff comparison."""
    original: str = Field(..., min_length=0)
    changed: str = Field(..., min_length=0)
    
    @model_validator(mode="after")
    def _validate_not_empty(self):
        """Ensure at least one input is non-empty."""
        if not self.original and not self.changed:
            raise ValueError("At least one of original or changed must be provided")
        return self


class DiffResponse(BaseModel):
    """Response from diff comparison."""
    success: bool = True
    lines: List[DiffLine]
    statistics: DiffStatistics
