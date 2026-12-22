"""SSE (Server-Sent Events) formatting helpers.

The frontend's parseChatStream() expects:
  event: <type>\n
  data: <json>\n
  \n
"""

import json
from typing import Any, Dict


def format_sse(event: str, data: Dict[str, Any]) -> str:
    """Format a single SSE event block."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
