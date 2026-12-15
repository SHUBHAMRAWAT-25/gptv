"""Shared FastAPI dependencies (auth, redis, settings)."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import Depends, Header, Request

from apex_backend.addons.auth.jwt_auth import is_auth_enabled, verify_jwt
from apex_backend.config.settings import Settings, get_settings
from apex_backend.core.logging.structured_logging import request_id_var


def get_settings_dep() -> Settings:
    return get_settings()


def get_request_id(request: Request) -> str:
    return request_id_var.get(None) or request.headers.get("X-Request-ID") or "-"


def bearer_payload(authorization: Annotated[Optional[str], Header()] = None) -> Optional[dict]:
    if not authorization or not is_auth_enabled():
        return None
    try:
        scheme, token = authorization.split(None, 1)
        if scheme.lower() != "bearer":
            return None
        return verify_jwt(token.strip())
    except ValueError:
        return None


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]