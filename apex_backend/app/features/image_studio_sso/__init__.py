"""Image Studio sign-in from APEX (feature flag IMAGE_GEN_SSO_ENABLED, default off).

When it is on, the Image generation bubble asks ``POST /image-generation/launch`` for a
link. The link carries a signed token that is good for one use within 60 seconds. The
Image Studio checks the token and signs the person in to the account set in the Studio's
own env file, so they skip its login page. APEX never holds that account's password.

This package is light to import: the token code (itsdangerous) loads only when a link is made.
"""

from app.features.image_studio_sso.config import (
    get_image_studio_sso_settings,
    mark_mounted,
    sso_ready,
)

__all__ = ["get_image_studio_sso_settings", "mark_mounted", "mount", "sso_ready"]


def mount(fastapi_app) -> bool:
    """Adds the launch route to ``fastapi_app`` when IMAGE_GEN_SSO_ENABLED is on. Returns True if added."""
    if not get_image_studio_sso_settings().enabled:
        return False
    from app.features.image_studio_sso.router import router

    fastapi_app.include_router(router)
    fastapi_app.include_router(router, prefix="/apex-backend")
    mark_mounted()
    return True
