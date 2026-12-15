"""
Session state manager — enforces the Base PPTX Rule.

THE BASE PPTX RULE (architectural invariant, do not violate):

    There is always ONE active working document per session: `active_deck`.
    Every edit, refinement, theme change, slide op operates on `active_deck`.

    - Fresh session + `generate_new` -> that deck becomes active_deck.
    - User uploads a .pptx + "use this as base" -> uploaded deck becomes
      active_deck. The raw upload is also archived as `source_upload`
      (never modified, never referenced by edits after conversion).
    - Any mutation snapshots current active_deck into `version_history`
      before applying the change, then increments the version number.
    - If the user uploads a second base mid-session, the OLD active_deck
      is pushed to version_history and the new upload takes its place.
    - `undo` restores the most recent snapshot from version_history.

The DeckState is serializable (dict -> JSON) so it can be persisted on
`store._apex_ppt_session` between turns.
"""

from __future__ import annotations

import copy
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


# ── Canonical in-memory slide representation ─────────────────────────────────
# A "Slide" object is the single source of truth that every stage reads and
# writes. The renderer translates this dict into python-pptx shapes.
#
# Shape contract (all keys optional unless noted):
#   index            : 1-based position in the deck (required after planning)
#   layout           : one of schemas.LAYOUTS (required)
#   action_title     : full declarative sentence — the slide's conclusion
#   subtitle         : optional supporting line under title
#   body_text        : long-form paragraph (title_body, quote_callout, etc.)
#   bullets          : list of full-sentence bullets (15-25 words each)
#   columns          : list of {header, items[]} for two_column / three_column
#   quadrants        : {tl, tr, bl, br} each {label, points[]} for 2x2 grids
#   cards            : list of {icon, headline, body} for stat_cards / cards
#   layout_variant   : persisted visual composition within the semantic layout
#   data_notice      : visible label identifying authorized illustrative data
#   visual           : {title, nodes:[{label, description}]} for supporting diagrams
#   timeline         : list of {date, title, description}
#   steps            : list of {number, title, description} for process_flow
#   table            : {headers, rows, highlight_col, footnote}
#   chart            : {kind, categories, series, annotation, analysis}
#   swot             : {strengths[], weaknesses[], opportunities[], threats[]}
#   pyramid          : list of {label, description} (top -> bottom)
#   fishbone         : {effect, bones: [{name, causes[]}]}
#   mekko            : {segments: [{label, width_pct, parts:[{label, pct}]}]}
#   image_ref        : key/URL for image_left_text_right (placeholder OK)
#   quote            : {text, attribution} for quote_callout
#   recommendation   : {headline, rationale, next_steps[]} for recommendation_card
#   insight          : "so what" annotation — REQUIRED for every data layout
#   speaker_notes    : presenter commentary — REQUIRED for every slide
#   confidence       : 0.0..1.0 — QA pass populates this
#   qa_flags         : list of warning strings (e.g. "depth_low", "no_insight")
#
# The renderer ignores unknown keys, so stages may attach metadata freely.


@dataclass
class DeckState:
    """The active working deck. One per session."""

    # Human title of the whole deck (cover slide uses this).
    title: str = "Untitled Presentation"
    subtitle: str = ""
    theme: str = "mckinsey_blue"
    # Narrative metadata from planner.
    narrative_arc: str = "SCR"
    situation: str = ""
    complication: str = ""
    resolution: str = ""
    # Audience/tone/depth snapshot (see profile.py).
    audience: str = "C-suite"
    tone: str = "consulting"
    depth: str = "standard"
    purpose: str = "persuade"
    # The actual slides. Each slide is a dict with the shape documented above.
    slides: List[Dict[str, Any]] = field(default_factory=list)
    # Version number — monotonically increasing on every mutation.
    version: int = 1
    # Last action description — "initial generation", "added 3 slides", etc.
    last_action: str = "created"
    # Grounding mode: "strict" (source-grounded) or "open" (prompt + general knowledge)
    grounding: str = "open"
    design_seed: int = 0
    # Background preference from the wizard (auto|light|dark|brand|neon).
    # It selects the theme upstream; retained here for edits/regeneration.
    bg_style: str = "auto"
    # Layout style preference from the wizard (auto|consulting|narrative|data|minimal).
    layout_bias: str = "auto"
    generation_request: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "DeckState":
        if not d:
            return cls()
        return cls(
            title=str(d.get("title", "Untitled Presentation")),
            subtitle=str(d.get("subtitle", "")),
            theme=str(d.get("theme", "mckinsey_blue")),
            narrative_arc=str(d.get("narrative_arc", "SCR")),
            situation=str(d.get("situation", "")),
            complication=str(d.get("complication", "")),
            resolution=str(d.get("resolution", "")),
            audience=str(d.get("audience", "C-suite")),
            tone=str(d.get("tone", "consulting")),
            depth=str(d.get("depth", "standard")),
            purpose=str(d.get("purpose", "persuade")),
            slides=list(d.get("slides", [])),
            version=int(d.get("version", 1)),
            last_action=str(d.get("last_action", "created")),
            grounding=str(d.get("grounding", "open")),
            design_seed=int(d.get("design_seed", 0)),
            bg_style=str(d.get("bg_style", "auto")),
            layout_bias=str(d.get("layout_bias", "auto")),
            generation_request=dict(d.get("generation_request") or {}),
        )


@dataclass
class SourceUpload:
    """Immutable record of the most recent user upload used as a base.

    This exists purely so the user can ask "go back to the original upload".
    It is NEVER used by any edit path — all edits target active_deck only.
    """
    filename: str
    raw_bytes_key: str = ""       # key into store.raw_bytes (avoids copying)
    slides_snapshot: List[Dict[str, Any]] = field(default_factory=list)
    uploaded_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VersionEntry:
    """One past version of active_deck, produced by snapshot-before-mutate."""
    version: int
    snapshot: Dict[str, Any]  # full DeckState.to_dict()
    action: str
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class SessionState:
    """Owns active_deck, source_upload, and version_history.

    Instances are attached to `store._apex_ppt_session` so they persist
    across turns in a single user session (same as the FileStore lifecycle).

    All mutations go through `commit(...)` which enforces the "snapshot
    before mutate, then bump version" invariant.
    """

    # Cap history to avoid unbounded memory growth — sessions can be long.
    MAX_HISTORY = 20

    def __init__(self, session_id: Optional[str] = None):
        self.session_id: str = session_id or str(uuid.uuid4())
        self.active_deck: Optional[DeckState] = None
        self.source_upload: Optional[SourceUpload] = None
        self.version_history: List[VersionEntry] = []
        self.pending_ppt_query: Optional[str] = None

    # ── Lifecycle helpers ──────────────────────────────────────────────

    def has_active_deck(self) -> bool:
        return self.active_deck is not None and bool(self.active_deck.slides)

    def set_active_deck(self, deck: DeckState, action: str) -> None:
        """Replace active_deck wholesale (generate_new / set_base / undo).

        The caller is responsible for snapshotting the outgoing deck if
        that is desired (e.g. `set_base` archives the old deck first).
        """
        deck.last_action = action
        self.active_deck = deck

    def commit(self, new_deck: DeckState, action: str) -> None:
        """Snapshot current active_deck, then install new_deck as active.

        This is the canonical path for every non-replacing mutation
        (add slide, edit slot, change theme, etc.).
        """
        if self.active_deck is not None:
            entry = VersionEntry(
                version=self.active_deck.version,
                snapshot=self.active_deck.to_dict(),
                action=self.active_deck.last_action or "",
            )
            self.version_history.append(entry)
            if len(self.version_history) > self.MAX_HISTORY:
                # Drop oldest — we never want history unbounded.
                self.version_history = self.version_history[-self.MAX_HISTORY:]

        # Bump version relative to the outgoing deck (or 1 if first commit).
        prev_version = self.active_deck.version if self.active_deck else 0
        new_deck.version = prev_version + 1
        new_deck.last_action = action
        self.active_deck = new_deck

    def undo(self) -> bool:
        """Restore the most recent snapshot from history.

        Returns True on success, False if history is empty.
        """
        if not self.version_history:
            return False
        entry = self.version_history.pop()
        self.active_deck = DeckState.from_dict(entry.snapshot)
        return True

    def restore_version(self, version: int) -> bool:
        """Restore a specific version number from history.

        Everything after the target is discarded — this is a destructive
        rewind, matching user intuition ("go back to version 2").
        """
        for i, entry in enumerate(self.version_history):
            if entry.version == version:
                self.active_deck = DeckState.from_dict(entry.snapshot)
                self.version_history = self.version_history[:i]
                return True
        return False

    def set_base(self, upload: SourceUpload, new_deck: DeckState) -> None:
        """User uploaded a new base. Archive old active_deck, install new one.

        This implements the rule: "If the user uploads a second .pptx
        mid-session and says 'use this now', the old active_deck is
        archived to version history."
        """
        if self.active_deck is not None:
            entry = VersionEntry(
                version=self.active_deck.version,
                snapshot=self.active_deck.to_dict(),
                action=f"archived before base replacement ({upload.filename})",
            )
            self.version_history.append(entry)
        self.source_upload = upload
        new_deck.version = (self.active_deck.version + 1) if self.active_deck else 1
        new_deck.last_action = f"set_base: {upload.filename}"
        self.active_deck = new_deck

    # ── Serialization (for debug / persistence) ────────────────────────

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "active_deck": self.active_deck.to_dict() if self.active_deck else None,
            "source_upload": self.source_upload.to_dict() if self.source_upload else None,
            "version_history": [v.to_dict() for v in self.version_history],
        }


def get_or_create_session(store) -> SessionState:
    """Fetch the per-session state from the FileStore, creating on demand.

    We attach the state to an attribute on store (not global) so multiple
    concurrent users never collide. The attribute name is deliberately
    underscored to avoid conflicts with existing store fields.
    """
    existing = getattr(store, "_apex_ppt_session", None)
    if isinstance(existing, SessionState):
        return existing
    session = SessionState()
    try:
        setattr(store, "_apex_ppt_session", session)
    except Exception:
        # Some store implementations may restrict setattr; fall back to
        # a detached session so the pipeline still runs for this turn.
        pass
    return session


def clone_deck(deck: DeckState) -> DeckState:
    """Deep-copy a DeckState so mutations to the clone don't leak.

    Used by edit paths that build a new deck from the old one and then
    `commit(...)` the result.
    """
    return DeckState.from_dict(copy.deepcopy(deck.to_dict()))
