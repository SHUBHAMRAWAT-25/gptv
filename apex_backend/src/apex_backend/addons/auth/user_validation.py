"""LDAP user check with Redis cache — mirrors analysis doc (LDAP + Redis).

Env:
  APEX_LDAP_URI — e.g. ldap://ldap.example.com:389 (if unset, optional skip mode applies)
  APEX_LDAP_BIND_DN / APEX_LDAP_BIND_PASSWORD — service bind
  APEX_LDAP_USER_SEARCH_BASE — search base DN
  APEX_LDAP_USER_FILTER — filter with {login_id} placeholder, default (uid={login_id})
  APEX_USER_VALIDATE_SKIP — when LDAP is not configured: 1 = allow any non-empty login (dev)
"""

from __future__ import annotations

import logging
import os
import re
from typing import Optional

from apex_backend.infrastructure import redis_store

logger = logging.getLogger("apex.user_validation")

_USER_VALID_TTL = int(os.environ.get("APEX_USER_VALID_CACHE_TTL", "300"))


def _redis_key(login_id: str) -> str:
    return f"user_valid:{login_id}"


def _ldap_lookup(login_id: str) -> bool:
    uri = os.environ.get("APEX_LDAP_URI", "").strip()
    if not uri:
        return _skip_mode_allow(login_id)

    try:
        from ldap3 import ALL, SUBTREE, Connection, Server
    except ImportError:
        logger.warning("ldap3 not installed; set APEX_USER_VALIDATE_SKIP=1 or pip install ldap3")
        return _skip_mode_allow(login_id)

    bind_dn = os.environ.get("APEX_LDAP_BIND_DN", "").strip()
    bind_pw = os.environ.get("APEX_LDAP_BIND_PASSWORD", "").strip()
    base = os.environ.get("APEX_LDAP_USER_SEARCH_BASE", "").strip()
    filt_tmpl = os.environ.get("APEX_LDAP_USER_FILTER", "(uid={login_id})").strip()

    if not bind_dn or not base:
        logger.warning("APEX_LDAP_URI set but BIND_DN or USER_SEARCH_BASE missing")
        return _skip_mode_allow(login_id)

    safe_id = re.sub(r"[^\w.@+-]", "", login_id)[:256]
    if safe_id != login_id.strip():
        return False

    try:
        filt = filt_tmpl.format(login_id=safe_id)
    except (KeyError, ValueError):
        filt = f"(uid={safe_id})"

    try:
        server = Server(uri, get_info=ALL)
        conn = Connection(
            server,
            user=bind_dn,
            password=bind_pw,
            auto_bind=True,
        )
        conn.search(
            search_base=base,
            search_filter=filt,
            search_scope=SUBTREE,
            attributes=["cn"],
            size_limit=1,
        )
        ok = len(conn.entries) > 0
        conn.unbind()
        return ok
    except Exception as e:
        logger.warning("LDAP validation failed for %r: %s", login_id, e)
        return False


def _skip_mode_allow(login_id: str) -> bool:
    """When LDAP is not configured: allow if APEX_USER_VALIDATE_SKIP is truthy (default)."""
    raw = os.environ.get("APEX_USER_VALIDATE_SKIP", "1").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    return bool((login_id or "").strip())


def validate_user(login_id: str) -> bool:
    """Return True if user passes LDAP (or skip mode when LDAP not configured)."""
    lid = (login_id or "").strip()
    if not lid:
        return False

    key = _redis_key(lid)
    try:
        r = redis_store.get_redis()
        cached: Optional[str] = r.get(key)
        if cached is not None:
            return cached == "1"
    except Exception as e:
        logger.warning("user_valid Redis read failed (continuing without cache): %s", e)

    ok = _ldap_lookup(lid)
    try:
        r = redis_store.get_redis()
        r.setex(key, _USER_VALID_TTL, "1" if ok else "0")
    except Exception as e:
        logger.warning("user_valid Redis write failed: %s", e)
    return ok
