from __future__ import annotations

from typing import Dict

from apex_backend.libs.tools.store import FileStore
from apex_backend.libs.tools.registry import tool
# ═══════════════════════════════════════════════════════════════════════════════
# MEMORY TOOLS (offered only for a verified user; see episodic_memory/turn_search.py)
# ═══════════════════════════════════════════════════════════════════════════════
@tool("search_past_conversations", "memory",
      "Search the user's own earlier chat messages by keywords (this conversation first, "
      "then older ones). Use it ONLY when the user asks about something they told you or "
      "discussed before and the LONG-TERM MEMORY CONTEXT does not contain the answer. "
      "Check that the results really answer the question; if not, search once more with "
      "different words, then say you could not find it. Never guess.",
      {"query": "2-5 specific words the user would have used (names, places, numbers)"})
def tool_search_past_conversations(args: Dict, store: FileStore) -> str:
    from apex_backend.episodic_memory import turn_search
    return turn_search.search(str(args.get("query") or args.get("keywords") or ""))
