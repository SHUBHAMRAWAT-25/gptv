import asyncio
import logging
import sys
import time
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import os

# ── Configure dual logging (console + file) for MCP client ───────────────────
_mcp_log_dir = Path(__file__).resolve().parents[3] / "logs"  # apex_backend/logs
_mcp_log_dir.mkdir(exist_ok=True)
_mcp_log_file = _mcp_log_dir / "mcp_flow.log"

_mcp_client_logger = logging.getLogger("apex.mcp.client")
_mcp_client_logger.setLevel(logging.DEBUG)
_mcp_client_logger.propagate = False

# Console handler (DEBUG+)
_console_handler = logging.StreamHandler(sys.stdout)
_console_handler.setLevel(logging.DEBUG)
_console_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-CLIENT] %(message)s",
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


_console_handler.addFilter(UTF8Filter())
_console_handler.setFormatter(_console_fmt)
_mcp_client_logger.addHandler(_console_handler)

# File handler (DEBUG+)
_file_handler = logging.FileHandler(_mcp_log_file, mode="a", encoding="utf-8")
_file_handler.setLevel(logging.DEBUG)
_file_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-CLIENT] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
_file_handler.setFormatter(_file_fmt)
_mcp_client_logger.addHandler(_file_handler)
# ─────────────────────────────────────────────────────────────────────────────

script_dir = os.path.dirname(os.path.abspath(__file__))
server_path = os.path.join(script_dir, "mcp_server.py")

_mcp_client_logger.info(
    "MCP_CLIENT_INIT: server_path=%s",
    server_path,
)

# The stdio transport only passes a small whitelist of environment variables (PATH, TEMP, …) to
# the server process. Forward the ones the scraper needs — NSE proxy/URL/cache settings and the
# standard proxy / CA-bundle variables — and nothing else (no LLM keys or DB passwords).
_FORWARDED_ENV_PREFIXES = ("NSE_", "APEX_MCP_")
_FORWARDED_ENV_NAMES = (
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "REQUESTS_CA_BUNDLE", "SSL_CERT_FILE", "SSL_CERT_DIR", "CURL_CA_BUNDLE", "PYTHONIOENCODING",
)


def _server_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k.startswith(_FORWARDED_ENV_PREFIXES) or k in _FORWARDED_ENV_NAMES}
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env

async def _call_nse_tool(tool_name: str, arguments: dict):
    """
    Async function that calls an MCP tool via stdio transport.
    """
    _mcp_client_logger.debug(
        "MCP_CLIENT_CALL_START: tool_name=%s arguments=%s",
        tool_name,
        str(arguments)[:500],
    )
    _mcp_client_logger.info(
        "MCP_CLIENT_CALL: invoking tool '%s' on MCP server",
        tool_name,
    )

    # Use the SAME interpreter that is running the backend (the venv python),
    # so the spawned MCP server has the `mcp` package + scraper deps installed.
    # Override with APEX_MCP_PYTHON=/path/to/python if you need a specific one.
    server_params = StdioServerParameters(
        command=os.environ.get("APEX_MCP_PYTHON") or sys.executable,
        args=[server_path],
        env=_server_env(),
    )

    _mcp_client_logger.debug(
        "MCP_CLIENT_STDIO: command=%s args=%s",
        server_params.command,
        " ".join(server_params.args or []),
    )

    try:
        async with stdio_client(server_params) as (read, write):
            _mcp_client_logger.debug("MCP_CLIENT_STDIO: connected — read/write streams opened")

            async with ClientSession(read, write) as session:
                _mcp_client_logger.debug("MCP_CLIENT_SESSION: initializing")
                _t0 = time.monotonic()
                init_result = await session.initialize()
                init_elapsed = time.monotonic() - _t0
                _mcp_client_logger.info(
                    "MCP_CLIENT_SESSION: initialization completed in %.2fs, server_info=%s",
                    init_elapsed,
                    str(init_result)[:300] if init_result else "None",
                )

                _mcp_client_logger.debug(
                    "MCP_CLIENT_CALL_TOOL: calling '%s' with args=%s",
                    tool_name,
                    str(arguments)[:500],
                )
                _t1 = time.monotonic()
                result = await session.call_tool(
                    tool_name,
                    arguments=arguments,
                )
                call_elapsed = time.monotonic() - _t1

                _mcp_client_logger.info(
                    "MCP_CLIENT_CALL_TOOL: '%s' completed in %.2fs",
                    tool_name,
                    call_elapsed,
                )

                # Log the result structure
                if result is not None:
                    _mcp_client_logger.debug(
                        "MCP_CLIENT_RESULT: type=%s content_len=%s",
                        type(result).__name__,
                        len(str(result)) if result else 0,
                    )
                    # Log content items
                    if hasattr(result, "content") and result.content:
                        _mcp_client_logger.info(
                            "MCP_CLIENT_RESULT: %d content item(s), first_item_type=%s",
                            len(result.content),
                            type(result.content[0]).__name__,
                        )
                        for idx, item in enumerate(result.content[:3]):
                            if hasattr(item, "text"):
                                _mcp_client_logger.info(
                                    "MCP_CLIENT_RESULT[%d]: text_len=%d preview=%s",
                                    idx,
                                    len(item.text) if item.text else 0,
                                    (item.text or "")[:200],
                                )
                    else:
                        _mcp_client_logger.info(
                            "MCP_CLIENT_RESULT: raw_result_preview=%s",
                            str(result)[:500],
                        )
                else:
                    _mcp_client_logger.warning("MCP_CLIENT_RESULT: result is None")

                return result

    except Exception as e:
        _mcp_client_logger.error(
            "MCP_CLIENT_ERROR: tool_name=%s error_type=%s error_msg=%s",
            tool_name,
            type(e).__name__,
            str(e),
            exc_info=True,
        )
        raise


def _root_causes(exc: BaseException) -> list:
    """Flatten (nested) ExceptionGroups from anyio/mcp into the real underlying exceptions."""
    subs = getattr(exc, "exceptions", None)
    if subs:
        out = []
        for s in subs:
            out.extend(_root_causes(s))
        return out
    return [exc]


def _describe(exc: BaseException) -> str:
    return "; ".join(f"{type(c).__name__}: {c}" for c in _root_causes(exc))[:800]


# Tools the in-process fallback can serve (same functions the MCP server wraps).
_INPROCESS_TOOLS = {"get_nse_bod", "get_nse_cxos"}


def _call_in_process(tool_name: str):
    """Run the NSE scraper directly in this process and wrap the output like an MCP CallToolResult.

    Used when the MCP server subprocess cannot be started (missing package in the spawned
    interpreter, restricted environment, …), so users still get the live / cached data.
    """
    import json as _json
    from mcp.types import CallToolResult, TextContent

    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from scrapper import bod as _bod  # noqa: E402

    fn = {"get_nse_bod": _bod.get_nse_bod, "get_nse_cxos": _bod.get_nse_cxos}[tool_name]
    try:
        data = fn()
        return CallToolResult(content=[TextContent(type="text", text=_json.dumps(data, ensure_ascii=False, indent=2))],
                              isError=False)
    except Exception as e:  # same shape the MCP server returns for a failing tool
        return CallToolResult(content=[TextContent(type="text", text=f"Error executing tool {tool_name}: {e}")],
                              isError=True)


def call_nse_tool(tool_name: str, arguments: dict):
    """
    Synchronous wrapper around the async MCP client.

    If the MCP server subprocess cannot be started, falls back to calling the scraper in-process
    (set APEX_MCP_NO_INPROCESS_FALLBACK=1 to disable).
    """
    _mcp_client_logger.info(
        "MCP_CLIENT_SYNC_CALL: tool_name=%s arguments=%s",
        tool_name,
        str(arguments)[:500],
    )
    try:
        result = asyncio.run(
            _call_nse_tool(tool_name, arguments)
        )
        _mcp_client_logger.info(
            "MCP_CLIENT_SYNC_CALL: tool_name=%s completed successfully",
            tool_name,
        )
        return result
    except Exception as e:
        _mcp_client_logger.error(
            "MCP_CLIENT_SYNC_ERROR: tool_name=%s root_cause=%s (command=%s server=%s)",
            tool_name,
            _describe(e),
            os.environ.get("APEX_MCP_PYTHON") or sys.executable,
            server_path,
            exc_info=True,
        )
        fallback_off = os.environ.get("APEX_MCP_NO_INPROCESS_FALLBACK", "").strip().lower() in ("1", "true", "yes")
        if tool_name in _INPROCESS_TOOLS and not fallback_off:
            _mcp_client_logger.warning(
                "MCP_CLIENT_FALLBACK: MCP server subprocess failed; calling %s in-process", tool_name)
            try:
                return _call_in_process(tool_name)
            except Exception as e2:
                _mcp_client_logger.error("MCP_CLIENT_FALLBACK_ERROR: %s", _describe(e2), exc_info=True)
                raise RuntimeError(f"MCP server failed ({_describe(e)}); in-process fallback failed ({_describe(e2)})") from e2
        raise RuntimeError(_describe(e)) from e


async def _list_nse_tools():
    server_params = StdioServerParameters(
        command=os.environ.get("APEX_MCP_PYTHON") or sys.executable,
        args=[server_path],
        env=_server_env(),
    )
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            return [
                {"name": t.name, "description": " ".join((t.description or "").split())}
                for t in (listed.tools or [])
            ]


_INPROCESS_TOOL_DESCRIPTIONS = {
    "get_nse_bod": "NSE India Board of Directors (live from nseindia, with last-good cache).",
    "get_nse_cxos": "NSE India CXOs / Key Management Personnel (live from nseindia, with last-good cache).",
}


def list_nse_tools():
    """Synchronous: the tools the NSE MCP server exposes, as [{"name", "description"}].

    If the MCP server subprocess cannot be started but the scraper loads in-process (the same
    fallback call_nse_tool uses), the tools are still usable, so they are listed as available.
    """
    _mcp_client_logger.info("MCP_CLIENT_LIST_TOOLS: requesting tool list")
    try:
        return asyncio.run(_list_nse_tools())
    except Exception as e:
        _mcp_client_logger.error("MCP_CLIENT_LIST_TOOLS_ERROR: root_cause=%s (command=%s server=%s)",
                                 _describe(e), os.environ.get("APEX_MCP_PYTHON") or sys.executable,
                                 server_path, exc_info=True)
        fallback_off = os.environ.get("APEX_MCP_NO_INPROCESS_FALLBACK", "").strip().lower() in ("1", "true", "yes")
        if fallback_off:
            raise RuntimeError(_describe(e)) from e
        try:
            if script_dir not in sys.path:
                sys.path.insert(0, script_dir)
            from scrapper import bod as _bod  # noqa: F401,E402 — proves the in-process path works
        except Exception as e2:
            raise RuntimeError(f"MCP server failed ({_describe(e)}); in-process fallback failed ({_describe(e2)})") from e2
        _mcp_client_logger.warning("MCP_CLIENT_LIST_TOOLS: subprocess failed; tools served in-process")
        return [{"name": n, "description": d} for n, d in _INPROCESS_TOOL_DESCRIPTIONS.items()]
