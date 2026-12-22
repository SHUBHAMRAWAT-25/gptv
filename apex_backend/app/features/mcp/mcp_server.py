import asyncio
import logging
import sys
import time
from pathlib import Path

# ── EARLY LOGGING (before FastMCP import) ─────────────────────────────────────
# Set up a basic console logger immediately so we can see import errors
_early_log_dir = Path(__file__).resolve().parents[3] / "logs"  # apex_backend/logs
_early_log_dir.mkdir(exist_ok=True)
_early_log_file = _early_log_dir / "mcp_flow.log"

_early_logger = logging.getLogger("apex.mcp.server.early")
_early_logger.setLevel(logging.DEBUG)
_early_logger.propagate = False

# Console handler (DEBUG+) - use stderr to avoid interfering with MCP protocol on stdout
# Use sys.__stderr__ instead of sys.stderr to avoid issues with wrapped streams
# that don't have fileno() method (e.g., FastMCP redirectors)
_early_console = logging.StreamHandler(sys.__stderr__)
_early_console.setLevel(logging.DEBUG)
_early_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-SERVER-INIT] %(message)s",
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


_early_console.addFilter(UTF8Filter())
_early_console.setFormatter(_early_fmt)
_early_logger.addHandler(_early_console)

# File handler (DEBUG+) — shares the same file as other MCP loggers
_early_file = logging.FileHandler(_early_log_file, mode="a", encoding="utf-8")
_early_file.setLevel(logging.DEBUG)
_early_file.setFormatter(_early_fmt)
_early_logger.addHandler(_early_file)
# ──────────────────────────────────────────────────────────────────────────────

_early_logger.info("MCP-SERVER-INIT: Step 1 — basic imports starting")

from mcp.server.fastmcp import FastMCP

_early_logger.info("MCP-SERVER-INIT: Step 2 — FastMCP imported successfully")

# ── Configure dual logging (console + file) for MCP flow ─────────────────────
_mcp_log_dir = Path(__file__).resolve().parents[3] / "logs"  # apex_backend/logs
_mcp_log_dir.mkdir(exist_ok=True)
_mcp_log_file = _mcp_log_dir / "mcp_flow.log"

_mcp_logger = logging.getLogger("apex.mcp.server")
_mcp_logger.setLevel(logging.DEBUG)
_mcp_logger.propagate = False

# Console handler (DEBUG+) - use stderr to avoid interfering with MCP protocol on stdout
# Use sys.__stderr__ instead of sys.stderr to avoid issues with wrapped streams
# that don't have fileno() method (e.g., FastMCP redirectors)
_console_handler = logging.StreamHandler(sys.__stderr__)
_console_handler.setLevel(logging.DEBUG)
_console_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-SERVER] %(message)s",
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
_mcp_logger.addHandler(_console_handler)

# File handler (DEBUG+)
_file_handler = logging.FileHandler(_mcp_log_file, mode="a", encoding="utf-8")
_file_handler.setLevel(logging.DEBUG)
_file_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-SERVER] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
_file_handler.setFormatter(_file_fmt)
_mcp_logger.addHandler(_file_handler)
# ──────────────────────────────────────────────────────────────────────────────

# Ensure the scrapper module is importable
_script_dir = Path(__file__).resolve().parent
_scrapper_dir = _script_dir / "scrapper"
if _scrapper_dir.is_dir():
    _scrapper_parent = str(_script_dir)
    if _scrapper_parent not in sys.path:
        sys.path.insert(0, _scrapper_parent)
        _early_logger.info("MCP-SERVER-INIT: Step 3a — added to sys.path: %s", _scrapper_parent)
else:
    _early_logger.warning("MCP-SERVER-INIT: Step 3 — scrapper directory not found at %s", _scrapper_dir)

_early_logger.info("MCP-SERVER-INIT: Step 4 — importing scrapper.bod")

try:
    from scrapper.bod import get_nse_bod as _orig_get_nse_bod
    from scrapper.bod import get_nse_cxos as _orig_get_nse_cxos
    _early_logger.info("MCP-SERVER-INIT: Step 5 — scrapper.bod imported successfully")
except ImportError as e:
    _early_logger.error("MCP-SERVER-INIT: Step 5 — FAILED to import scrapper.bod: %s", e)
    _early_logger.error("MCP-SERVER-INIT: sys.path=%s", sys.path)
    _early_logger.error("MCP-SERVER-INIT: __file__=%s", __file__)
    raise

mcp = FastMCP("Knowledge Base MCP")

@mcp.tool()
def get_nse_bod():
    """
    when user ask query regarding, National Stock Exchange (NSE)
    board of directors or any particular person from board of directors. depending on users query
    provide either particular person from board of director's detail or complete board of directors people
    """
    _mcp_logger.debug("TOOL_CALL: get_nse_bod invoked")
    _mcp_logger.info("TOOL_CALL: get_nse_bod — fetching NSE Board of Directors")
    try:
        _mcp_logger.debug("SCRAPPER_CALL: calling scrapper.bod.get_nse_bod()")
        _t0 = time.monotonic()
        result = _orig_get_nse_bod()
        elapsed = time.monotonic() - _t0
        _mcp_logger.info(
            "SCRAPPER_RESULT: get_nse_bod succeeded in %.2fs, returned %d director(s)",
            elapsed,
            len(result.get("directors") or []) if isinstance(result, dict) else len(result or []),
        )
        return result
    except Exception as e:
        _mcp_logger.error(
            "SCRAPPER_ERROR: get_nse_bod failed — type=%s msg=%s",
            type(e).__name__,
            str(e),
            exc_info=True,
        )
        raise

@mcp.tool()
def get_nse_cxos():
    """
    when user ask query regarding, National Stock Exchange (NSE)
    CXO's and Key Management Personnel, this tool is called.
    """
    _mcp_logger.debug("TOOL_CALL: get_nse_cxos invoked")
    _mcp_logger.info("TOOL_CALL: get_nse_cxos — fetching NSE CXOs / Key Management Personnel")
    try:
        _mcp_logger.debug("SCRAPPER_CALL: calling scrapper.bod.get_nse_cxos()")
        _t0 = time.monotonic()
        result = _orig_get_nse_cxos()
        elapsed = time.monotonic() - _t0
        _mcp_logger.info(
            "SCRAPPER_RESULT: get_nse_cxos succeeded in %.2fs, returned %d CXO(s)",
            elapsed,
            len(result.get("cxos") or []) if isinstance(result, dict) else len(result or []),
        )
        return result
    except Exception as e:
        _mcp_logger.error(
            "SCRAPPER_ERROR: get_nse_cxos failed — type=%s msg=%s",
            type(e).__name__,
            str(e),
            exc_info=True,
        )
        raise

if __name__ == "__main__":
    _mcp_logger.info("MCP_SERVER_START: Knowledge Base MCP server starting (stdio mode)")
    _mcp_logger.info("MCP_SERVER_CONFIG: log_file=%s", _mcp_log_file)
    # NOTE: never print() here — stdout is the MCP JSON-RPC channel; logs go to stderr / mcp_flow.log.
    try:
        asyncio.run(mcp.run_stdio_async())
    except KeyboardInterrupt:
        _mcp_logger.info("MCP_SERVER_STOP: MCP server stopped by user (Ctrl+C)")
    except Exception as e:
        _mcp_logger.error(
            "MCP_SERVER_ERROR: MCP server crashed — type=%s msg=%s",
            type(e).__name__,
            str(e),
            exc_info=True,
        )
        raise

    