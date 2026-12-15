"""HTTP middleware: require valid Bearer JWT (analysis doc flow)."""

from __future__ import annotations

import os

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .jwt_auth import is_auth_enabled, validate_bearer_token


def _exempt_paths() -> set:
    raw = os.environ.get(
        "APEX_JWT_AUTH_EXEMPT_PATHS",
        "/health,/docs,/openapi.json,/redoc,/diagram,/diagram/api,/ticker-messages",
    )
    # Add /diagram/api/diagram to cover the full path
    base_paths = {p.strip() for p in raw.split(",") if p.strip()}
    base_paths.add("/diagram/api/diagram")
    # Ensure /ticker-messages is always exempt
    base_paths.add("/ticker-messages")
    return base_paths


def _artifacts_exempt_enabled() -> bool:
    """GET /artifacts/{uuid} — opaque IDs; skip JWT so downloads work if Node↔Python HS256 differs."""
    return os.environ.get("APEX_JWT_ARTIFACTS_EXEMPT", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _is_jwt_exempt(request: Request) -> bool:
    path = request.scope.get("path") or ""
    method = (request.method or "").upper()
    exempt_paths = _exempt_paths()

    # Check exact match
    if path in exempt_paths:
        return True

    # Check if path starts with any exempt path (for nested routes)
    for exempt_path in exempt_paths:
        if path.startswith(exempt_path):
            return True

    # Exempt all diagram-related paths
    if path.startswith("/diagram"):
        return True

    if _artifacts_exempt_enabled() and method == "GET" and path.startswith("/artifacts/"):
        return True
    return False


class JWTAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not is_auth_enabled():
            return await call_next(request)

        if request.method == "OPTIONS":
            return await call_next(request)

        if _is_jwt_exempt(request):
            return await call_next(request)

        auth_header = request.headers.get("Authorization")
        if auth_header:
            try:
                scheme, token = auth_header.split(None, 1)
                if scheme.lower() == "bearer" and validate_bearer_token(token.strip()):
                    return await call_next(request)
            except ValueError:
                pass

        # Import here to avoid circular imports at module load
        from apex_backend.core.logging.structured_logging import request_id_var
        req_id = request_id_var.get(None) or "-"

        return JSONResponse(
            status_code=401,
            content={
                "success": False,
                "error_code": "AUTH_INVALID_TOKEN",
                "message": "Authentication required. Please provide a valid Bearer token.",
                "request_id": req_id,
            },
            headers={"X-Request-ID": req_id},
        )
