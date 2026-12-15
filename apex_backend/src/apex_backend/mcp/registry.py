"""Per-user registry of added MCP connectors, and their tools as chat-agent ToolDefs.

Stored as JSON (``APEX_MCP_REGISTRY_PATH``, default <apex_backend>/data/mcp_connectors.json):
    {"<login_id>": [{"id", "name", "slug", "url", "transport", "token", "enabled", "tools": [...],
                     "status", "error", "created_at", "last_checked"}]}

Connectors are private to the user who added them: their tools are only offered in that user's chat.
Access tokens are stored server-side and never returned to the browser (``public_view``).
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import remote

MAX_CONNECTORS_PER_USER = int(os.environ.get("APEX_MCP_MAX_CONNECTORS", "10"))
_LOCK = threading.RLock()
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{1,39}$")


def _path() -> Path:
    p = Path(os.environ.get("APEX_MCP_REGISTRY_PATH") or (Path(__file__).resolve().parent.parent / "data" / "mcp_connectors.json"))
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load() -> Dict[str, List[Dict[str, Any]]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:
        return {}


def _save(data: Dict[str, List[Dict[str, Any]]]) -> None:
    p = _path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")[:30] or "connector"


def public_view(c: Dict[str, Any]) -> Dict[str, Any]:
    """What the UI may see (no token)."""
    return {
        "id": c["id"], "name": c["name"], "slug": c["slug"], "url": c["url"], "transport": c.get("transport"),
        "enabled": c.get("enabled", True), "status": c.get("status"), "error": c.get("error"),
        "has_token": bool(c.get("token")), "created_at": c.get("created_at"), "last_checked": c.get("last_checked"),
        "tools": [{"name": t["name"], "description": t.get("description", "")} for t in c.get("tools", [])],
    }


def _user_key(login_id: str) -> str:
    key = (login_id or "").strip()
    if not key or key == "__settings__":
        raise remote.ConnectorError("Could not identify the user.")
    return key


# ── per-user switch: "Use MCP connectors in chat" ────────────────────────────────
# Stored under a reserved key so it never collides with a login id.
_SETTINGS_KEY = "__settings__"


def get_mcp_enabled(login_id: str) -> bool:
    """False when the user switched MCP off: chat then uses no connector, built-in NSE tools included."""
    try:
        user = _user_key(login_id)
    except remote.ConnectorError:
        return True
    with _LOCK:
        return bool(((_load().get(_SETTINGS_KEY) or {}).get(user) or {}).get("mcp_enabled", True))


def set_mcp_enabled(login_id: str, enabled: bool) -> bool:
    user = _user_key(login_id)
    with _LOCK:
        data = _load()
        settings = data.setdefault(_SETTINGS_KEY, {})
        settings.setdefault(user, {})["mcp_enabled"] = bool(enabled)
        _save(data)
    return bool(enabled)


# ── CRUD ────────────────────────────────────────────────────────────────────────

def list_connectors(login_id: str) -> List[Dict[str, Any]]:
    user = _user_key(login_id)
    with _LOCK:
        return [dict(c) for c in _load().get(user, [])]


def get_connector(login_id: str, connector_id: str) -> Optional[Dict[str, Any]]:
    return next((c for c in list_connectors(login_id) if c["id"] == connector_id), None)


def add_connector(login_id: str, name: str, url: str, token: Optional[str] = None) -> Dict[str, Any]:
    """Validate, connect, discover tools, then save. Raises ConnectorError with a user-facing message."""
    user = _user_key(login_id)
    name = (name or "").strip()
    if not _NAME_RE.match(name):
        raise remote.ConnectorError("Name must be 2–40 characters: letters, numbers, spaces, '-', '_' or '.'.")
    url = remote.validate_url(url)
    token = (token or "").strip() or None

    existing = list_connectors(user)
    if len(existing) >= MAX_CONNECTORS_PER_USER:
        raise remote.ConnectorError(f"You can add up to {MAX_CONNECTORS_PER_USER} connectors.")
    slug = slugify(name)
    if any(c["slug"] == slug for c in existing):
        raise remote.ConnectorError(f"You already have a connector named '{name}'.")
    if any(c["url"] == url for c in existing):
        raise remote.ConnectorError("You already added a connector for that URL.")

    tools, transport, _host = remote.discover(url, token)  # network: outside the lock
    if not tools:
        raise remote.ConnectorError("Connected, but the server exposes no tools.")

    connector = {
        "id": uuid.uuid4().hex[:12], "name": name, "slug": slug, "url": url, "transport": transport,
        "token": token, "enabled": True, "tools": tools, "status": "ok", "error": None,
        "created_at": _now(), "last_checked": _now(),
    }
    with _LOCK:
        data = _load()
        items = data.setdefault(user, [])
        if any(c["slug"] == slug for c in items):
            raise remote.ConnectorError(f"You already have a connector named '{name}'.")
        items.append(connector)
        _save(data)
    return connector


def _update(login_id: str, connector_id: str, **changes) -> Dict[str, Any]:
    user = _user_key(login_id)
    with _LOCK:
        data = _load()
        for c in data.get(user, []):
            if c["id"] == connector_id:
                c.update(changes)
                _save(data)
                return dict(c)
    raise remote.ConnectorError("Connector not found.")


def remove_connector(login_id: str, connector_id: str) -> None:
    user = _user_key(login_id)
    with _LOCK:
        data = _load()
        before = len(data.get(user, []))
        data[user] = [c for c in data.get(user, []) if c["id"] != connector_id]
        if len(data[user]) == before:
            raise remote.ConnectorError("Connector not found.")
        _save(data)


def set_enabled(login_id: str, connector_id: str, enabled: bool) -> Dict[str, Any]:
    return _update(login_id, connector_id, enabled=bool(enabled))


def refresh_connector(login_id: str, connector_id: str) -> Dict[str, Any]:
    c = get_connector(login_id, connector_id)
    if not c:
        raise remote.ConnectorError("Connector not found.")
    try:
        tools, transport, _ = remote.discover(c["url"], c.get("token"), c.get("transport") or "auto")
        return _update(login_id, connector_id, tools=tools, transport=transport, status="ok", error=None,
                       last_checked=_now())
    except remote.ConnectorError as exc:
        return _update(login_id, connector_id, status="error", error=str(exc), last_checked=_now())


# ── chat integration ────────────────────────────────────────────────────────────

def _tool_id(slug: str, tool: str) -> str:
    return f"{slug}__{re.sub(r'[^A-Za-z0-9_]+', '_', tool)}"[:64]


def _params_from_schema(schema: Dict[str, Any]) -> Dict[str, str]:
    props = (schema or {}).get("properties") or {}
    required = set((schema or {}).get("required") or [])
    out = {}
    for k, v in props.items():
        v = v if isinstance(v, dict) else {}
        desc = f"{v.get('type', 'any')}{' (required)' if k in required else ''}"
        if v.get("description"):
            desc += f" — {v['description']}"
        out[k] = desc[:200]
    return out


def tool_defs_for_user(login_id: str) -> Dict[str, Any]:
    """{tool_id: ToolDef} for the user's enabled, healthy connectors (for FileStore.remote_mcp_tools)."""
    from apex_backend.libs.tools import ToolDef  # local import: universal_tools imports this package

    defs: Dict[str, Any] = {}
    try:
        connectors = list_connectors(login_id)
    except remote.ConnectorError:
        return defs
    for c in connectors:
        if not c.get("enabled", True) or not c.get("tools"):
            continue
        for t in c["tools"]:
            tid = _tool_id(c["slug"], t["name"])

            def _fn(args, store, _c=c, _t=t["name"]):
                try:
                    return remote.call_tool(_c["url"], _c.get("transport") or "auto", _c.get("token"), _t, args or {})
                except remote.ConnectorError as exc:
                    return f"[ERROR] {_c['name']}: {exc} Do not answer from memory."

            defs[tid] = ToolDef(
                name=tid,
                category="mcp",
                description=f"[MCP connector '{c['name']}' — tool '{t['name']}'] {t.get('description') or ''}".strip(),
                parameters=_params_from_schema(t.get("input_schema") or {}),
                function=_fn,
            )
            defs[tid].connector = {"id": c["id"], "name": c["name"], "slug": c["slug"], "tool": t["name"],
                                   "input_schema": t.get("input_schema") or {}}
    return defs
