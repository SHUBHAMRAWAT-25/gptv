"""Custom HS256 JWT validation (no PyJWT) — matches jwt_detailed_analysis spec.

Env:
  APEX_JWT_SECRET — signing secret (must be changed from default in production)
  APEX_JWT_AUTH_ENABLED — set to 0/false/no to disable Bearer checks (local dev only)
  APEX_JWT_MAX_ISSUED_AGE_SEC — reject if now - iat exceeds this (default 3600; was 30s, too short for streaming)
  APEX_JWT_MAX_TOKEN_TTL_SEC — reject if exp - iat exceeds this (default 86400; was 60s)
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import logging
import os
from typing import Any, Dict, Optional

_logger = logging.getLogger("apex.jwt_auth")

_DEFAULT_SECRET = "a-string-secret-at-least-256-bits-long"

# Stale-iat and max token lifetime (HS256 custom policy; see validate_and_decode_token)
_JWT_MAX_ISSUED_AGE_SEC = int(os.environ.get("APEX_JWT_MAX_ISSUED_AGE_SEC", "3600"))
_JWT_MAX_TOKEN_TTL_SEC = int(os.environ.get("APEX_JWT_MAX_TOKEN_TTL_SEC", "86400"))


def _auth_enabled_raw() -> str:
    return os.environ.get("APEX_JWT_AUTH_ENABLED", "1").strip().lower()


def is_auth_enabled() -> bool:
    return _auth_enabled_raw() not in ("0", "false", "no", "off")


def get_jwt_secret() -> str:
    secret = os.environ.get("APEX_JWT_SECRET", _DEFAULT_SECRET)
    if secret == _DEFAULT_SECRET:
        is_prod = os.environ.get("APEX_ENV", "").lower() in ("production", "prod") or \
                  os.environ.get("NODE_ENV", "").lower() == "production"
        if is_prod:
            raise RuntimeError(
                "APEX_JWT_SECRET must be set to a strong secret in production. "
                "The default value is not secure."
            )
        _logger.warning(
            "APEX_JWT_SECRET is the default insecure value. "
            "Set APEX_JWT_SECRET in your environment before going to production."
        )
    return secret


def base64_url_decode(data: str) -> str:
    # Padding for URL-safe base64 (RFC 4648)
    pad = (4 - len(data) % 4) % 4
    data = data + "=" * pad
    return base64.b64decode(data).decode()


def base64_url_encode(data: bytes) -> str:
    return base64.b64encode(data).decode().replace("+", "-").replace("/", "_").rstrip("=")


def validate_and_decode_token(
    token: str,
    secret_key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Validate structure, claims, timing, signature; return payload or None."""
    if not token:
        return None
    secret_key = secret_key if secret_key is not None else get_jwt_secret()

    parts = token.split(".")
    if len(parts) != 3:
        return None

    try:
        header = json.loads(base64_url_decode(parts[0]))
        payload = json.loads(base64_url_decode(parts[1]))
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
        return None

    signature = parts[2]

    if header.get("alg") != "HS256":
        return None

    required_claims = [
        "sub",
        "aud",
        "iss",
        "iat",
        "nbf",
        "exp",
        "jti",
        "permissions",
    ]
    if not all(claim in payload for claim in required_claims):
        return None

    now = int(datetime.datetime.now().timestamp())
    if payload["exp"] < now:
        return None
    if now < int(payload["nbf"]):
        return None
    if now - int(payload["iat"]) > _JWT_MAX_ISSUED_AGE_SEC:
        return None
    if int(payload["exp"]) - int(payload["iat"]) > _JWT_MAX_TOKEN_TTL_SEC:
        return None

    expected_sig = hmac.HMAC(
        secret_key.encode(),
        (parts[0] + "." + parts[1]).encode(),
        hashlib.sha256,
    ).digest()

    if not hmac.compare_digest(signature, base64_url_encode(expected_sig)):
        return None

    return payload


def verify_jwt(token: str, secret_key: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Validate JWT and return claims; alias for tests and legacy callers.

    ``validate_bearer_token`` delegates here so patches on ``verify_jwt`` apply to auth.
    """
    return validate_and_decode_token(token, secret_key)


def validate_bearer_token(token: str, secret_key: Optional[str] = None) -> bool:
    """Verify JWT (same semantics as analysis doc)."""
    return verify_jwt(token, secret_key) is not None
