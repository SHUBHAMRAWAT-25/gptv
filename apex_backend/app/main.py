"""FastAPI application entry point.

Run with (must use ``apex_backend`` as the working directory):

  cd apex_backend
  python -m app.main

Windows: ``start_backend.bat`` or ``start_backend.ps1`` in ``coding_assistant``.

If port 9010 is busy, set ``APEX_PORT=9011`` or stop the other process.
If the reloader misbehaves, set ``APEX_RELOAD=0``.
"""

import os
import sys

# ── Repo root: apex_backend/ (holds llm.env and the app package)
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_CODING_ASSISTANT_DIR = os.path.dirname(_THIS_DIR)
if _CODING_ASSISTANT_DIR not in sys.path:
    sys.path.insert(0, _CODING_ASSISTANT_DIR)

# ── Load llm.env before any route imports llm_client
from app.core.config.env_bootstrap import (  # noqa: E402
    load_monorepo_env,
)

_env_loaded = load_monorepo_env(_CODING_ASSISTANT_DIR)

# ── Configure structured JSON logging FIRST (before any imports that log) ─────
from app.core.logging.structured_logging import configure_logging, get_logger  # noqa: E402
configure_logging()

# Initialize enhanced API logging system
from app.core.logging.api_logger import setup_logging  # noqa: E402
setup_logging()

logger = get_logger("apex.main")
if _env_loaded:
    logger.info("env files loaded: %s", _env_loaded)
else:
    logger.warning(
        "no env file loaded (expected coding_assistant/llm.env); set keys via OS env",
    )

import json  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402

from app.core.middleware.request_id import RequestIdMiddleware  # noqa: E402
from app.core.middleware.cache_control import CacheControlMiddleware  # noqa: E402
from app.core.middleware.api_logging import APILoggingMiddleware  # noqa: E402
from app.api.router import include_routers  # noqa: E402  (the one router list)
from app.shared.storage.artifact_store import artifact_store  # noqa: E402
from app.core.auth.auth_middleware import JWTAuthMiddleware  # noqa: E402

# ── Episodic Memory imports ────────────────────────────────────────────────────
from app.features.memory.config import EpisodicMemoryConfig  # noqa: E402
from app.features.memory.service.manager import MemoryManager  # noqa: E402
from app.features.memory.api import build_router as build_memory_router  # noqa: E402
from app.features.memory.runtime import set_memory_manager  # noqa: E402

# ── Rate limiter (slowapi) ─────────────────────────────────────────────────────
try:
    from slowapi import Limiter, _rate_limit_exceeded_handler  # type: ignore
    from slowapi.util import get_remote_address  # type: ignore
    from slowapi.errors import RateLimitExceeded  # type: ignore
    limiter = Limiter(key_func=get_remote_address)
    _RATE_LIMITING_AVAILABLE = True
except ImportError:
    logger.warning("slowapi not installed — rate limiting is DISABLED")
    limiter = None
    _RATE_LIMITING_AVAILABLE = False


# ── Startup validation ─────────────────────────────────────────────────────────

def _validate_startup() -> None:
    """Warn loudly about insecure defaults in production."""
    from app.core.config.settings import get_settings

    settings = get_settings()
    is_prod = settings.is_production

    # JWT secret check
    jwt_secret = settings.apex_jwt_secret
    if settings.jwt_secret_insecure:
        if is_prod:
            logger.error(
                "STARTUP ABORTED: APEX_JWT_SECRET is the default insecure value in production. "
                "Set a strong random secret via the APEX_JWT_SECRET environment variable."
            )
            raise SystemExit(1)
        else:
            logger.warning(
                "APEX_JWT_SECRET is the default value — set a strong secret before deploying to production!"
            )

    # CORS wildcard check
    allowed_origins_raw = settings.apex_allowed_origins
    if not allowed_origins_raw and is_prod:
        logger.warning(
            "APEX_ALLOWED_ORIGINS is not set in production — CORS is currently allowing ALL origins (*). "
            "Set APEX_ALLOWED_ORIGINS=https://yourdomain.com to restrict this."
        )


_validate_startup()


# ── Allowed origins (CORS) ─────────────────────────────────────────────────────

def _get_allowed_origins() -> list[str]:
    from app.core.config.settings import get_settings

    return get_settings().allowed_origins_list()


# Global reference to MemoryManager for access from routes_chat
_memory_manager: MemoryManager = None  # type: ignore

@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Initialize episodic memory and marketplace tables when possible.
    
    Follows ADR-04 graceful degradation strategy:
    - MemoryManager starts even if Qdrant/embeddings are unavailable
    - Chat continues to work regardless of memory service status
    - Feature flag SEMANTIC_SEARCH_ENABLED controls full enablement
    """
    global _memory_manager
    
    # ── Initialize Episodic Memory ─────────────────────────────────────────
    try:
        config = EpisodicMemoryConfig.from_env()
        _memory_manager = MemoryManager(config=config)
        await _memory_manager.start()
        
        logger.info(
            "Episodic Memory initialized: enabled=%s semantic_search=%s",
            config.semantic_search_enabled,
            config.semantic_search_enabled,
        )
    except Exception as exc:
        logger.warning(
            "Episodic Memory initialization skipped: %s. "
            "Chat will work without semantic memory.",
            exc,
        )
        # Create a disabled manager as fallback
        _memory_manager = MemoryManager(config=EpisodicMemoryConfig.disabled())

    # ── Episodic Memory API Routes ──────────────────────────────────────────
    # Registered here (not at module scope) because _memory_manager is only
    # set once this lifespan hook actually runs - at module import time it
    # is still None, so registering the router there (as this code
    # previously did) silently never mounted /memory/* at all.
    memory_router = build_memory_router(_memory_manager)
    app.include_router(memory_router)
    app.state.memory_manager = _memory_manager
    set_memory_manager(_memory_manager)
    logger.info("Episodic Memory API routes registered at /memory/*")

    # ── Initialize Marketplace ─────────────────────────────────────────────
    # SKIP marketplace initialization for episodic memory testing
    # (marketplace uses a different Oracle instance that may not be available)
    logger.info("marketplace initialization skipped for episodic memory testing")

    try:
        from app.features.spell.service import warm_spellchecker

        warm_spellchecker()
        logger.info("SymSpell dictionary loaded")
    except Exception as exc:
        logger.warning("SymSpell initialization skipped: %s", exc)

    yield
    
    # ── Shutdown ───────────────────────────────────────────────────────────
    if _memory_manager:
        try:
            await _memory_manager.stop()
            logger.info("Episodic Memory stopped gracefully")
        except Exception as exc:
            logger.warning("Error stopping Episodic Memory: %s", exc)


app = FastAPI(
    title="APEX Backend",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=_lifespan,
)

# ── Rate limiting state ────────────────────────────────────────────────────────
if _RATE_LIMITING_AVAILABLE and limiter:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ── Middleware stack (order matters: outermost runs first) ─────────────────────
# 1. Request-ID + access logging
app.add_middleware(RequestIdMiddleware)

# 2. Cache control to prevent 304 Not Modified responses
app.add_middleware(CacheControlMiddleware)

# 2. CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=_get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

# 3. JWT Bearer gate (disable with APEX_JWT_AUTH_ENABLED=0)
app.add_middleware(JWTAuthMiddleware)


# ── Global exception handler ───────────────────────────────────────────────────

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch any unhandled exception and return a structured JSON 500.

    Never exposes stack traces or exception messages to the caller in production.
    The full traceback is always logged server-side for debugging.
    """
    from app.core.logging.structured_logging import request_id_var
    import traceback
    req_id = request_id_var.get(None) or "-"
    logger.error(
        "Unhandled exception: %s",
        exc,
        exc_info=True,
        extra={"request_id": req_id, "path": str(request.url.path)},
    )
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "error_code": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected error occurred. Please try again.",
            "request_id": req_id,
        },
    )


# ── Routers (the list and its order live in app/api/router.py) ────────────────
include_routers(app)

# Episodic Memory API routes (/memory/*) are registered inside _lifespan()
# above, once _memory_manager actually exists - see the comment there.


# ── Artifact download ─────────────────────────────────────────────────────────
import re
from urllib.parse import quote


def _make_content_disposition(filename: str) -> str:
    """Generate RFC 6266 compliant Content-Disposition header.
    
    Handles special characters and non-ASCII filenames properly.
    """
    # Sanitize filename - remove path separators and control characters
    safe_name = re.sub(r"[^\w\-\.]", "_", filename)
    safe_name = safe_name[:200]  # Limit length
    if not safe_name:
        safe_name = "download.pptx"
    
    # RFC 6266 format: filename* for UTF-8, filename as fallback
    encoded_name = quote(filename, safe="")
    return f'attachment; filename="{safe_name}"; filename*=UTF-8\'\'{encoded_name}'


@app.get("/artifacts/{download_id}")
async def download_artifact(download_id: str):
    entry = artifact_store.get(download_id)
    if entry is None:
        return JSONResponse(
            status_code=404,
            content={
                "success": False,
                "error_code": "ARTIFACT_NOT_FOUND",
                "message": "Artifact not found or has expired.",
            },
        )
    data, filename, mime = entry
    return Response(
        content=data,
        media_type=mime,
        headers={"Content-Disposition": _make_content_disposition(filename)},
    )


# ── Dev server entrypoint ─────────────────────────────────────────────────────
if __name__ == "__main__":
    import socket
    import uvicorn

    port = int(os.environ.get("APEX_PORT", "5001"))
    reload = os.environ.get("APEX_RELOAD", "1").strip().lower() not in ("0", "false", "no")

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", port))
    except OSError as e:
        print(
            f"ERROR: Cannot bind to 127.0.0.1:{port} ({e}).\n"
            f"  Another process may already be using this port.\n"
            f"  Stop the other server, or run with a different port, e.g.  APEX_PORT=9011",
            file=sys.stderr,
        )
        raise SystemExit(1) from e
    finally:
        probe.close()

    print(f"Starting APEX backend on http://127.0.0.1:{port}  (reload={reload})")
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=port,
        reload=reload,
        log_level="info",
    )
