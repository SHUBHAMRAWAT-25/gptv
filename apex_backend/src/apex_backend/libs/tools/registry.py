from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

from apex_backend.libs.tools.store import FileStore

# ═══════════════════════════════════════════════════════════════════════════════
# Tool Registry
# ═══════════════════════════════════════════════════════════════════════════════
@dataclass
class ToolDef:
    name: str
    category: str        # "pdf", "excel", "word", "csv", "code", "general", "mcp"
    description: str
    parameters: Dict[str, str]
    function: Any        # callable(args, store) -> str

TOOLS: Dict[str, ToolDef] = {}

def tool(name: str, category: str, description: str, parameters: Dict[str, str]):
    """Decorator to register a universal tool."""
    def decorator(func):
        TOOLS[name] = ToolDef(
            name=name, category=category, description=description,
            parameters=parameters, function=func
        )
        return func
    return decorator

def get_enabled_tools(store: FileStore) -> List[ToolDef]:
    """Return only tools whose category has matching files."""
    enabled = []
    mcp_off = bool(getattr(store, "mcp_disabled", False))  # user switched MCP connectors off
    for t in TOOLS.values():
        if t.category == "mcp" and mcp_off:
            continue
        if t.category == "general":
            enabled.append(t)
        elif t.category == "mcp":
            enabled.append(t)
        elif t.category == "pdf" and store.pdf_indexes:
            enabled.append(t)
        elif t.category == "excel" and store.excel_files:
            enabled.append(t)
        elif t.category == "word" and store.word_files:
            enabled.append(t)
        elif t.category == "csv" and store.csv_files:
            enabled.append(t)
        elif t.category == "code" and store.code_files:
            enabled.append(t)
        elif t.category == "html" and store.html_files:
            enabled.append(t)
        elif t.category == "email" and store.email_files:
            enabled.append(t)
        elif t.category == "memory" and _past_conversation_search_available():
            enabled.append(t)
    # Tools from MCP connectors the current user added (set per chat turn by routes_chat).
    if not mcp_off:
        enabled.extend((getattr(store, "remote_mcp_tools", None) or {}).values())
    return enabled

def _past_conversation_search_available() -> bool:
    """True when chat.memory_integration bound the past-conversation search for this turn."""
    try:
        from apex_backend.episodic_memory import turn_search
        return turn_search.available()
    except Exception:
        return False

def run_tool(name: str, args: Dict, store: FileStore) -> str:
    """Execute a tool by name."""
    remote_tools = getattr(store, "remote_mcp_tools", None) or {}
    if getattr(store, "mcp_disabled", False) and (
        name in remote_tools or (name in TOOLS and TOOLS[name].category == "mcp")
    ):
        return f"[ERROR] '{name}' is an MCP connector tool, and MCP connectors are switched off for this user."
    if name in remote_tools:
        try:
            return remote_tools[name].function(dict(args or {}), store)
        except Exception as e:
            return f"[ERROR] Tool '{name}' failed: {e}"
    if name not in TOOLS:
        available = [t.name for t in get_enabled_tools(store)]
        return f"[ERROR] Unknown tool: {name}. Available: {available}"
    try:
        args = dict(args or {})
        # Models often use pdf_file; all PDF tools expect file=
        if args.get("pdf_file") and not (args.get("file") or "").strip():
            args["file"] = args["pdf_file"]
        return TOOLS[name].function(args, store)
    except Exception as e:
        return f"[ERROR] Tool '{name}' failed: {e}"

def format_tool_descriptions(tools: List[ToolDef]) -> str:
    """Format tool descriptions for the system prompt."""
    by_cat: Dict[str, List[ToolDef]] = {}
    for t in tools:
        by_cat.setdefault(t.category, []).append(t)

    cat_icons = {
        "pdf": "📄", "excel": "📊", "word": "📝",
        "csv": "📈", "code": "💻", "html": "🌐", "email": "✉️", "general": "🔧", "mcp": ""
    }

    sections = []
    for cat, cat_tools in by_cat.items():
        icon = cat_icons.get(cat, "🔧")
        lines = [f"\n### {icon} {cat.upper()} Tools"]
        for t in cat_tools:
            params_str = ", ".join(f'"{k}": <{v}>' for k, v in t.parameters.items())
            lines.append(f"  **{t.name}** — {t.description}")
            if params_str:
                lines.append(f"    Args: {{{params_str}}}")
        sections.append("\n".join(lines))

    return "\n".join(sections)


