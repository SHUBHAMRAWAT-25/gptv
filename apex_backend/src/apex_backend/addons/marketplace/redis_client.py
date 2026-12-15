"""Dedicated Redis connection for marketplace (separate pool from core ``apex_backend.redis_store``).

Main chat/conversations use REDIS_*; marketplace uses MARKETPLACE_REDIS_* with fallbacks.
redis-py 5+: TLS uses ``rediss://`` URLs (no ``ssl=`` on ConnectionPool).

Env:
  MARKETPLACE_REDIS_HOST   (default: REDIS_HOST or 127.0.0.1)
  MARKETPLACE_REDIS_PORT   (default: REDIS_PORT or 6379)
  MARKETPLACE_REDIS_DB     (default: 1 — keep 0 for main APEX keys)
  MARKETPLACE_REDIS_PASSWORD (default: REDIS_PASSWORD if set)
  MARKETPLACE_REDIS_USERNAME (default: REDIS_USERNAME)
  MARKETPLACE_REDIS_TLS    (default: REDIS_TLS, false)
"""

from __future__ import annotations

import os
import ssl
from typing import Any, Dict
from urllib.parse import quote_plus

import redis


def _connection_pool() -> redis.ConnectionPool:
    host = os.environ.get("MARKETPLACE_REDIS_HOST", os.environ.get("REDIS_HOST", "127.0.0.1"))
    port = int(os.environ.get("MARKETPLACE_REDIS_PORT", os.environ.get("REDIS_PORT", "6379")))
    db = int(os.environ.get("MARKETPLACE_REDIS_DB", "1"))
    pw = (os.environ.get("MARKETPLACE_REDIS_PASSWORD", os.environ.get("REDIS_PASSWORD", "") or "")
        ).strip()
    user = (os.environ.get("MARKETPLACE_REDIS_USERNAME", os.environ.get("REDIS_USERNAME", "") or "")
        ).strip()
    tls_raw = os.environ.get("MARKETPLACE_REDIS_TLS", os.environ.get("REDIS_TLS", ""))
    tls = tls_raw.strip().lower() in ("1", "true", "yes")

    if tls:
        if user and pw:
            auth = f"{quote_plus(user)}:{quote_plus(pw)}@"
        elif pw:
            auth = f":{quote_plus(pw)}@"
        else:
            auth = ""
        url = f"rediss://{auth}{host}:{port}/{db}"
        return redis.ConnectionPool.from_url(
            url,
            decode_responses=True,
            max_connections=20,
            ssl_cert_reqs=ssl.CERT_NONE,
        )

    kw: Dict[str, Any] = {
        "host": host,
        "port": port,
        "db": db,
        "decode_responses": True,
        "max_connections": 20,
    }
    if pw:
        kw["password"] = pw
        if user:
            kw["username"] = user
    return redis.ConnectionPool(**kw)


_pool = _connection_pool()


def get_redis() -> redis.Redis:
    return redis.Redis(connection_pool=_pool)


def redis_health() -> Dict[str, Any]:
    """Ping marketplace Redis; same shape idea as apex_backend.redis_store.redis_health."""
    try:
        r = get_redis()
        ok = bool(r.ping())
        return {"status": "connected" if ok else "error", "target": "marketplace_redis"}
    except Exception as e:
        return {"status": "disconnected", "error": str(e), "target": "marketplace_redis"}
