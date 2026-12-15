
"""Universal Tool Registry Specialized tools for every file type.

Supports: PDF, Excel, Word/DOCX, PowerPoint (.pptx slide text), CSV, Email (.eml / .msg),
Code (Java/TS/Python/HTML/XML/JSON), HTML. Other extensions are stored as text/code where possible.
Tools are auto-enabled based on what the user uploads.
Each tool follows the same interface: (args: dict, store: FileStore) -> str
"""

import io
import os
import re
import time
import json
import difflib
from collections import defaultdict
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field
import logging
import sys
import time
from pathlib import Path

from apex_backend.mcp.mcp_client import call_nse_tool

# ── Configure dual logging (console + file) for MCP flow in universal_tools ──
_ut_mcp_log_dir = Path(__file__).resolve().parents[4] / "logs"  # apex_backend/logs
_ut_mcp_log_dir.mkdir(exist_ok=True)
_ut_mcp_log_file = _ut_mcp_log_dir / "mcp_flow.log"

_ut_mcp_logger = logging.getLogger("apex.mcp.tools")
_ut_mcp_logger.setLevel(logging.DEBUG)
_ut_mcp_logger.propagate = False

# Console handler (DEBUG+)
# Use sys.__stdout__ instead of sys.stdout to avoid issues with wrapped streams
# that don't have fileno() method (e.g., FastMCP redirectors)
_ut_console_handler = logging.StreamHandler(sys.__stdout__)
_ut_console_handler.setLevel(logging.DEBUG)
_ut_console_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-TOOLS] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)


class UTF8Filter(logging.Filter):
    """Filter to ensure all log messages are UTF-8 compatible."""

    def filter(self, record):
        # Ensure message is a string
        if isinstance(record.msg, bytes):
            try:
                record.msg = record.msg.decode("utf-8", errors="replace")
            except Exception:
                record.msg = "[non-UTF-8 message]"
        # Ensure args are also converted
        if record.args:
            converted_args = []
            for arg in record.args:
                if isinstance(arg, bytes):
                    try:
                        converted_args.append(arg.decode("utf-8", errors="replace"))
                    except Exception:
                        converted_args.append("[non-UTF-8 value]")
                else:
                    converted_args.append(arg)
            record.args = tuple(converted_args)
        return True


_ut_console_handler.addFilter(UTF8Filter())
_ut_console_handler.setFormatter(_ut_console_fmt)
_ut_mcp_logger.addHandler(_ut_console_handler)

# File handler (DEBUG+) — shares the same file as other MCP loggers
_ut_file_handler = logging.FileHandler(_ut_mcp_log_file, mode="a", encoding="utf-8")
_ut_file_handler.setLevel(logging.DEBUG)
_ut_file_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-TOOLS] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
_ut_file_handler.setFormatter(_ut_file_fmt)
_ut_mcp_logger.addHandler(_ut_file_handler)
# ─────────────────────────────────────────────────────────────────────────────


