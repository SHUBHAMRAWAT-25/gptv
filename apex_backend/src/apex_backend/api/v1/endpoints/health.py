"""GET /health and GET /ready — observability endpoints.

/health — lightweight liveness check (always fast, no external deps)
/ready  — readiness check: verifies Redis is reachable.
          Returns 503 if any dependency is unhealthy so load balancers /
          k8s can stop sending traffic.
"""

import time
from typing import Any, Dict

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from apex_backend.core.logging.structured_logging import get_logger
from apex_backend.infrastructure import redis_store

logger = get_logger("apex.health")
router = APIRouter()

_START_TIME = time.time()
_VERSION = "1.0.0"


@router.get("/health")
async def health():
    """Liveness probe — always returns 200 if the process is running."""
    return {
        "status": "ok",
        "version": _VERSION,
        "timestamp": time.time(),
        "uptime_seconds": round(time.time() - _START_TIME, 1),
    }


@router.get("/ready")
async def ready():
    """Readiness probe — checks all external dependencies.

    Returns 200 if everything is healthy, 503 with details if not.
    """
    checks: Dict[str, Any] = {}
    all_ok = True

    # ── Redis check ────────────────────────────────────────────────────────────
    t0 = time.perf_counter()
    try:
        r = redis_store.get_redis()
        r.ping()
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        checks["redis"] = {"status": "ok", "latency_ms": latency_ms}
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        logger.warning("Readiness check: Redis unhealthy: %s", exc)
        checks["redis"] = {"status": "error", "error": "Redis unavailable", "latency_ms": latency_ms}
        all_ok = False

    status_code = 200 if all_ok else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ok" if all_ok else "degraded",
            "checks": checks,
            "timestamp": time.time(),
            "version": _VERSION,
        },
    )
