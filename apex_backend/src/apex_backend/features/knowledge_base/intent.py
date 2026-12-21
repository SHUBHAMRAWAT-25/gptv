"""
When a chat turn goes to the Knowledge Base.

Agreed rule: only while the "Knowledge Base" feature-list item is selected (the frontend sends
hint ``"knowledge base"`` with every message, follow-ups included) AND the flag is on. Nothing
is inferred from the message text, so the rest of chat behaves exactly as before.
"""

from __future__ import annotations

from typing import Optional

from .config import get_knowledge_base_settings

KNOWLEDGE_BASE_HINT = "knowledge base"


def is_knowledge_base_hint(hint: Optional[str]) -> bool:
    return (hint or "").strip().lower() == KNOWLEDGE_BASE_HINT


def wants_knowledge_base(hint: Optional[str]) -> bool:
    """True only for the Knowledge Base item, and only while KNOWLEDGE_BASE_ENABLED is on."""
    if not is_knowledge_base_hint(hint):
        return False
    return get_knowledge_base_settings().enabled
