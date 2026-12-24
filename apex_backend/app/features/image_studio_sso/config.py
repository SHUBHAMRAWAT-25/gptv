"""Image Studio sign-in settings, read at call time.

Keys (in llm.env, the same values on every APEX server):
  IMAGE_GEN_SSO_ENABLED  true/false, default false.
  IMAGE_GEN_SSO_SECRET   at least 32 characters; must equal STUDIO_APEX_HANDOFF_SECRET
                         in the Image Studio's env file.
  IMAGE_GEN_SSO_URL      optional; the Studio's hand-off address. Default: the scheme and
                         host of IMAGE_GEN_REDIRECT_URL plus /api/auth/apex-handoff.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

MIN_SECRET_LENGTH = 32
HANDOFF_PATH = "/api/auth/apex-handoff"

_TRUE = ("1", "true", "yes", "on")
# Set when the launch route is added to the app (routes are added only with the flag on at start).
_mounted = False


def _read(key: str) -> str:
    """Live value of ``key`` (env files, then the process environment), as the redirect URL uses."""
    from app.features.image_generation.api import live_env_value

    return live_env_value(key)


def _http_url(raw: str) -> str | None:
    p = urlparse(raw)
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    return raw


def _handoff_url() -> str | None:
    explicit = _read("IMAGE_GEN_SSO_URL")
    if explicit:
        return _http_url(explicit)
    redirect = _read("IMAGE_GEN_REDIRECT_URL")
    if not redirect:
        return None
    if "://" not in redirect:
        redirect = "https://" + redirect
    p = urlparse(redirect)
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    return f"{p.scheme}://{p.netloc}{HANDOFF_PATH}"


@dataclass(frozen=True)
class ImageStudioSsoSettings:
    enabled: bool
    secret: str
    handoff_url: str | None

    @property
    def configured(self) -> bool:
        return bool(self.enabled and len(self.secret) >= MIN_SECRET_LENGTH and self.handoff_url)

    def __repr__(self) -> str:  # never show the secret
        return (
            f"ImageStudioSsoSettings(enabled={self.enabled}, "
            f"secret_set={bool(self.secret)}, handoff_url={self.handoff_url!r})"
        )


def get_image_studio_sso_settings() -> ImageStudioSsoSettings:
    enabled = _read("IMAGE_GEN_SSO_ENABLED").lower() in _TRUE
    if not enabled:
        return ImageStudioSsoSettings(enabled=False, secret="", handoff_url=None)
    return ImageStudioSsoSettings(
        enabled=True,
        secret=_read("IMAGE_GEN_SSO_SECRET"),
        handoff_url=_handoff_url(),
    )


def mark_mounted() -> None:
    global _mounted
    _mounted = True


def sso_ready() -> bool:
    """True when the launch route is served and every setting is in place."""
    return _mounted and get_image_studio_sso_settings().configured
