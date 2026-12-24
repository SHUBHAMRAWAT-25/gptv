"""POST /image-generation/launch: a one-time sign-in link to the Image Studio.

The route always needs a valid APEX JWT (Bearer), even when APEX_JWT_AUTH_ENABLED is off,
because the link signs the caller in to the Image Studio. Logs nothing about the person or the token.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.features.image_studio_sso.config import get_image_studio_sso_settings

router = APIRouter(tags=["image-studio-sso"])

_NO_STORE = {"Cache-Control": "no-store"}


def _has_valid_jwt(request: Request) -> bool:
    scheme, _, token = (request.headers.get("Authorization") or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return False
    from app.core.auth.jwt_auth import validate_bearer_token

    try:
        return validate_bearer_token(token.strip())
    except Exception:
        return False


@router.post("/image-generation/launch")
async def image_studio_launch(request: Request):
    settings = get_image_studio_sso_settings()
    if not settings.configured:
        return JSONResponse(
            {"success": False, "error": "Image Studio sign-in is not configured."},
            status_code=404,
            headers=_NO_STORE,
        )
    if not _has_valid_jwt(request):
        return JSONResponse(
            {"success": False, "error": "Sign in to APEX first."},
            status_code=401,
            headers=_NO_STORE,
        )
    from app.features.image_studio_sso.handoff_token import launch_url

    url = launch_url(settings.handoff_url, settings.secret)
    return JSONResponse({"success": True, "url": url}, headers=_NO_STORE)
