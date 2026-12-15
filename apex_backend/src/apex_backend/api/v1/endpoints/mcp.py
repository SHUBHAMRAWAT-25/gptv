"""MCP connector status for the UI: which NSE MCP tools exist and how fresh their data is.

GET /mcp/tools → {"success", "server": "ok"|"error", "tools": [{name, title, description, sample_prompt,
                  last_fetched_at, cached_entries}], "error"?}
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from fastapi import APIRouter

from apex_backend.core.logging.structured_logging import get_logger

router = APIRouter(tags=["mcp"])
logger = get_logger("apex.routes_mcp")

# UI metadata for known tools (the authoritative tool list comes from the MCP server itself).
_TOOL_UI = {
    "get_nse_bod": {
        "title": "NSE Board of Directors",
        "sample_prompt": "Who are the members of the NSE Board of Directors?",
        "cache_key": "nse_bod",
        "items_key": "directors",
    },
    "get_nse_cxos": {
        "title": "NSE Key Management Personnel (CXOs)",
        "sample_prompt": "Who is the MD & CEO of NSE, and who are the other key management personnel?",
        "cache_key": "nse_kmp",
        "items_key": "cxos",
    },
}


def _cache_info(cache_key: str, items_key: str) -> dict:
    # Same default as scrapper/bod.py: <apex_backend package>/logs/mcp_cache
    base = Path(os.environ.get("NSE_MCP_CACHE_DIR") or (Path(__file__).resolve().parent / "logs" / "mcp_cache"))
    try:
        data = json.loads((base / f"{cache_key}.json").read_text(encoding="utf-8"))
        return {"last_fetched_at": data.get("fetched_at"), "cached_entries": len(data.get(items_key) or [])}
    except Exception:
        return {"last_fetched_at": None, "cached_entries": 0}


@router.get("/mcp/tools")
async def list_mcp_tools():
    from apex_backend.mcp.mcp_client import list_nse_tools

    try:
        # Spawns the stdio MCP server and asks it for its tools (proves the connector works end-to-end).
        tools = await asyncio.wait_for(asyncio.to_thread(list_nse_tools), timeout=45)
        server, error = "ok", None
    except Exception as exc:  # report, don't fail the page
        logger.warning("MCP tool listing failed: %s: %s", type(exc).__name__, exc)
        tools = [{"name": n, "description": ""} for n in _TOOL_UI]
        server, error = "error", f"MCP server could not be started: {type(exc).__name__}"

    out = []
    for t in tools:
        ui = _TOOL_UI.get(t["name"], {})
        out.append({
            "name": t["name"],
            "title": ui.get("title", t["name"]),
            "description": t.get("description", ""),
            "sample_prompt": ui.get("sample_prompt", ""),
            **(_cache_info(ui["cache_key"], ui["items_key"]) if ui else {"last_fetched_at": None, "cached_entries": 0}),
        })
    body = {"success": server == "ok", "server": server, "tools": out}
    if error:
        body["error"] = error
    return body


# ── User-added MCP connectors ───────────────────────────────────────────────────
# login_id comes from the Next.js proxy (same identity the chat request carries).

from fastapi import Body, Query  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from apex_backend.mcp import registry  # noqa: E402
from apex_backend.mcp.remote import ConnectorError  # noqa: E402


def _err(exc: Exception, status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"success": False, "error": str(exc)})


@router.get("/mcp/connectors")
async def list_connectors(login_id: str = Query(...)):
    try:
        return {
            "success": True,
            "mcp_enabled": registry.get_mcp_enabled(login_id),
            "connectors": [registry.public_view(c) for c in registry.list_connectors(login_id)],
        }
    except ConnectorError as exc:
        return _err(exc)


@router.get("/mcp/settings")
async def get_settings(login_id: str = Query(...)):
    return {"success": True, "mcp_enabled": registry.get_mcp_enabled(login_id)}


@router.put("/mcp/settings")
async def put_settings(payload: dict = Body(...)):
    """Master switch: when off, chat uses no MCP connector at all (built-in NSE ones included)."""
    try:
        enabled = registry.set_mcp_enabled(str(payload.get("login_id") or ""), bool(payload.get("enabled", True)))
        logger.info("MCP connectors switched %s", "on" if enabled else "off")
        return {"success": True, "mcp_enabled": enabled}
    except ConnectorError as exc:
        return _err(exc)


@router.post("/mcp/connectors")
async def add_connector(payload: dict = Body(...)):
    try:
        c = await asyncio.to_thread(
            registry.add_connector,
            str(payload.get("login_id") or ""),
            str(payload.get("name") or ""),
            str(payload.get("url") or ""),
            payload.get("token") or None,
        )
        logger.info("MCP connector added name=%s tools=%d", c["name"], len(c["tools"]))
        return {"success": True, "connector": registry.public_view(c)}
    except ConnectorError as exc:
        return _err(exc)
    except Exception as exc:
        logger.exception("MCP connector add failed")
        return _err(Exception(f"Could not add the connector: {type(exc).__name__}"), 500)


@router.delete("/mcp/connectors/{connector_id}")
async def delete_connector(connector_id: str, login_id: str = Query(...)):
    try:
        registry.remove_connector(login_id, connector_id)
        return {"success": True}
    except ConnectorError as exc:
        return _err(exc, 404)


@router.patch("/mcp/connectors/{connector_id}")
async def update_connector(connector_id: str, payload: dict = Body(...)):
    try:
        c = registry.set_enabled(str(payload.get("login_id") or ""), connector_id, bool(payload.get("enabled", True)))
        return {"success": True, "connector": registry.public_view(c)}
    except ConnectorError as exc:
        return _err(exc, 404)


@router.post("/mcp/connectors/{connector_id}/refresh")
async def refresh_connector(connector_id: str, payload: dict = Body(...)):
    try:
        c = await asyncio.to_thread(registry.refresh_connector, str(payload.get("login_id") or ""), connector_id)
        return {"success": c.get("status") == "ok", "connector": registry.public_view(c), "error": c.get("error")}
    except ConnectorError as exc:
        return _err(exc, 404)
