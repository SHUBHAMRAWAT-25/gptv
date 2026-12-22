"""Client for user-added (remote) MCP servers — Streamable HTTP, with SSE as a fallback.

Every call opens a short-lived session (connect → initialize → list/call → close), so nothing
is held open between chat turns. All functions here are synchronous wrappers; call them from a
worker thread (the chat agent already runs in one; FastAPI routes use asyncio.to_thread).
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import socket
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from mcp import ClientSession
from mcp.client.sse import sse_client

# Streamable HTTP client API differs across mcp 1.x releases; support all of them.
#   newer (≈1.2x+): streamable_http_client(url, http_client=...) + create_mcp_http_client(...)
#   older (1.8+):   streamablehttp_client(url, headers=..., timeout=...)
#   very old:       no Streamable HTTP client → SSE only
try:
    from mcp.client.streamable_http import streamable_http_client
    _HTTP_API = "new"
except ImportError:  # pragma: no cover - depends on the installed mcp version
    try:
        from mcp.client.streamable_http import streamablehttp_client  # type: ignore
        _HTTP_API = "old"
    except ImportError:
        _HTTP_API = None

CONNECT_TIMEOUT_S = float(os.environ.get("APEX_MCP_REMOTE_TIMEOUT_S", "20"))
CALL_TIMEOUT_S = float(os.environ.get("APEX_MCP_REMOTE_CALL_TIMEOUT_S", "60"))
MAX_TOOLS = 50
MAX_RESULT_CHARS = int(os.environ.get("APEX_MCP_REMOTE_MAX_RESULT_CHARS", "12000"))


class ConnectorError(Exception):
    """A user-facing problem with a remote MCP server (bad URL, unreachable, auth, …)."""


# ── URL policy ──────────────────────────────────────────────────────────────────

def _flag(name: str, default: str = "0") -> bool:
    return (os.environ.get(name) or default).strip().lower() in ("1", "true", "yes", "on")


def _allow_http() -> bool:
    """http:// to non-internal (public) addresses — normally never needed."""
    return _flag("APEX_MCP_ALLOW_HTTP")


def _allowed_networks() -> List[ipaddress._BaseNetwork]:
    """Optional allow-list, e.g. APEX_MCP_ALLOWED_NETWORKS=10.0.0.0/8,172.16.0.0/12 (empty = no restriction)."""
    nets = []
    for part in (os.environ.get("APEX_MCP_ALLOWED_NETWORKS") or "").split(","):
        part = part.strip()
        if part:
            try:
                nets.append(ipaddress.ip_network(part, strict=False))
            except ValueError:
                pass
    return nets


def _is_internal(ip: ipaddress._BaseAddress) -> bool:
    return ip.is_private or ip.is_loopback


def validate_url(url: str) -> str:
    """Return the normalised URL or raise ConnectorError.

    Built for internal MCP servers that NSE departments host on internal IP addresses:
      * https:// always allowed; http:// allowed when the host is an internal (private / loopback)
        address such as 10.x.x.x, 172.16–31.x.x, 192.168.x.x. http:// to a public address only with
        APEX_MCP_ALLOW_HTTP=1.
      * APEX_MCP_ALLOWED_NETWORKS (optional CIDR list) restricts connectors to those networks.
      * Never credentials in the URL, cloud-metadata, link-local, multicast or unspecified addresses.
    """
    url = (url or "").strip()
    p = urlparse(url)
    if p.scheme not in ("https", "http") or not p.hostname:
        raise ConnectorError("Enter a full MCP server URL, for example http://10.10.1.25:8000/mcp")
    if p.username or p.password:
        raise ConnectorError("Do not put credentials in the URL; use the access token field instead.")
    try:
        port = p.port or (443 if p.scheme == "https" else 80)
    except ValueError:
        raise ConnectorError("The port in the URL is not valid.")
    try:
        infos = socket.getaddrinfo(p.hostname, port)
    except socket.gaierror:
        raise ConnectorError(f"The host '{p.hostname}' could not be resolved.")
    ips = {ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos}
    for ip in ips:
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast or str(ip) == "169.254.169.254":
            raise ConnectorError("That address is not allowed for an MCP connector.")
    nets = _allowed_networks()
    if nets and not all(any(ip in n for n in nets) for ip in ips):
        raise ConnectorError("That address is outside the networks allowed for MCP connectors.")
    if p.scheme == "http" and not _allow_http() and not all(_is_internal(ip) for ip in ips):
        raise ConnectorError("Use https:// for servers outside the internal network.")
    return url


# ── HTTP client (TLS / proxy / timeouts) ─────────────────────────────────────────

def _ssl_verify():
    """APEX_MCP_CA_BUNDLE=/path/to/internal-ca.pem trusts an internal CA (for https:// to internal servers);
    APEX_MCP_TLS_VERIFY=0 disables certificate checks (last resort)."""
    ca = (os.environ.get("APEX_MCP_CA_BUNDLE") or "").strip()
    if ca:
        import ssl

        return ssl.create_default_context(cafile=ca)
    return _flag("APEX_MCP_TLS_VERIFY", "1")


def _client_factory(headers: Optional[Dict[str, str]] = None, timeout: Optional[httpx.Timeout] = None,
                    auth: Optional[httpx.Auth] = None) -> httpx.AsyncClient:
    """httpx client for MCP connections. Internal MCP servers are reached directly: proxy settings from
    the environment (HTTP_PROXY / HTTPS_PROXY) are ignored unless APEX_MCP_USE_ENV_PROXY=1."""
    kwargs: Dict[str, Any] = {
        "timeout": timeout or httpx.Timeout(CONNECT_TIMEOUT_S, read=CALL_TIMEOUT_S),
        "verify": _ssl_verify(),
        "trust_env": _flag("APEX_MCP_USE_ENV_PROXY"),
    }
    if headers is not None:
        kwargs["headers"] = headers
    if auth is not None:
        kwargs["auth"] = auth
    return httpx.AsyncClient(**kwargs)


# ── sessions ────────────────────────────────────────────────────────────────────

def _headers(token: Optional[str]) -> Optional[Dict[str, str]]:
    return {"Authorization": f"Bearer {token}"} if token else None


def _transports(url: str, transport: str) -> List[str]:
    if _HTTP_API is None:  # installed mcp has no Streamable HTTP client
        return ["sse"]
    if transport in ("streamable_http", "sse"):
        return [transport]
    return ["sse", "streamable_http"] if urlparse(url).path.rstrip("/").endswith("/sse") else ["streamable_http", "sse"]


def _factory_kwargs(fn) -> Dict[str, Any]:
    """Pass our httpx client factory where the installed mcp version supports it (older 1.x may not)."""
    try:
        import inspect

        if "httpx_client_factory" in inspect.signature(fn).parameters:
            return {"httpx_client_factory": _client_factory}
    except (TypeError, ValueError):
        pass
    return {}


async def _with_session(url: str, transport: str, token: Optional[str], fn):
    hdrs = _headers(token)
    if transport == "sse":
        async with sse_client(url, headers=hdrs, timeout=CONNECT_TIMEOUT_S,
                              **_factory_kwargs(sse_client)) as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), CONNECT_TIMEOUT_S)
                return await fn(session)
    if _HTTP_API == "old":
        async with streamablehttp_client(url, headers=hdrs, timeout=CONNECT_TIMEOUT_S,
                                         **_factory_kwargs(streamablehttp_client)) as (read, write, _sid):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), CONNECT_TIMEOUT_S)
                return await fn(session)
    timeout = httpx.Timeout(CONNECT_TIMEOUT_S, read=CALL_TIMEOUT_S)
    async with _client_factory(headers=hdrs, timeout=timeout) as http_client:
        async with streamable_http_client(url, http_client=http_client) as (read, write, _sid):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), CONNECT_TIMEOUT_S)
                return await fn(session)


def _friendly(exc: BaseException) -> str:
    """Flatten anyio ExceptionGroups and turn transport errors into a short message."""
    leaves: List[BaseException] = []

    def walk(e: BaseException):
        subs = getattr(e, "exceptions", None)
        if subs:
            for s in subs:
                walk(s)
        else:
            leaves.append(e)

    walk(exc)
    text = " | ".join(f"{type(e).__name__}: {e}" for e in leaves)[:400]
    low = text.lower()
    if "401" in low or "403" in low or "unauthorized" in low or "forbidden" in low:
        return "The server rejected the request (check the access token)."
    if "connect" in low or "timeout" in low or "timed out" in low or "resolve" in low:
        return "Could not connect to the MCP server (check the URL and that the server is running)."
    if "404" in low or "405" in low:
        return "No MCP endpoint at that URL (check the path, e.g. /mcp or /sse)."
    return f"The MCP server could not be used: {text or type(exc).__name__}"


def _run(coro_factory, url: str, transport: str, token: Optional[str], timeout: float) -> Tuple[Any, str]:
    """Try each candidate transport; return (result, transport_used)."""
    last: Optional[BaseException] = None
    for tr in _transports(url, transport):
        try:
            return asyncio.run(asyncio.wait_for(_with_session(url, tr, token, coro_factory), timeout)), tr
        except BaseException as exc:  # ExceptionGroup / CancelledError from anyio task groups
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            last = exc
    raise ConnectorError(_friendly(last) if last else "Unknown error")


# ── public API ──────────────────────────────────────────────────────────────────

def discover(url: str, token: Optional[str] = None, transport: str = "auto") -> Tuple[List[Dict[str, Any]], str, str]:
    """Connect and list tools. Returns (tools, transport_used, server_name)."""

    async def fn(session: ClientSession):
        listed = await session.list_tools()
        return [
            {
                "name": t.name,
                "description": " ".join((t.description or "").split())[:1000],
                "input_schema": t.inputSchema or {"type": "object", "properties": {}},
            }
            for t in (listed.tools or [])[:MAX_TOOLS]
        ]

    tools, used = _run(fn, url, transport, token, CONNECT_TIMEOUT_S + 10)
    return tools, used, urlparse(url).hostname or ""


def call_tool(url: str, transport: str, token: Optional[str], tool: str, args: Dict[str, Any]) -> str:
    """Call one tool; returns text. Raises ConnectorError for connection / tool errors."""

    async def fn(session: ClientSession):
        return await session.call_tool(tool, arguments=args or {})

    result, _ = _run(fn, url, transport, token, CALL_TIMEOUT_S)
    parts: List[str] = []
    for c in getattr(result, "content", None) or []:
        if getattr(c, "text", None) is not None:
            parts.append(c.text)
        elif getattr(c, "type", "") in ("image", "audio"):
            parts.append(f"[{c.type} content omitted]")
        elif getattr(c, "resource", None) is not None:
            parts.append(getattr(c.resource, "text", None) or f"[resource {getattr(c.resource, 'uri', '')}]")
    if not parts and getattr(result, "structuredContent", None) is not None:
        parts.append(json.dumps(result.structuredContent, ensure_ascii=False))
    text = "\n".join(parts).strip()
    if getattr(result, "isError", False):
        raise ConnectorError(f"The tool '{tool}' returned an error: {text[:300]}")
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + "\n…[truncated]"
    return text or "(the tool returned no content)"
