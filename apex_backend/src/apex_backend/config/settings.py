"""Centralized application settings (env vars unchanged for backward compatibility)."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import List, Optional

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
except ImportError:  # pragma: no cover
    from pydantic import BaseSettings  # type: ignore

    SettingsConfigDict = None  # type: ignore


_DEFAULT_JWT_SECRET = "a-string-secret-at-least-256-bits-long"


class Settings(BaseSettings):
    """APEX backend configuration loaded from environment."""

    if SettingsConfigDict is not None:
        model_config = SettingsConfigDict(extra="ignore", env_prefix="")

    apex_env: str = ""
    apex_port: int = 5001
    apex_reload: str = "1"
    apex_jwt_secret: str = _DEFAULT_JWT_SECRET
    apex_jwt_auth_enabled: str = "1"
    apex_allowed_origins: str = ""
    apex_agent_timeout_s: int = 600
    apex_max_inflight_requests: int = 500
    apex_max_inflight_per_user: int = 3

    @property
    def is_production(self) -> bool:
        env = (self.apex_env or os.environ.get("NODE_ENV", "")).lower()
        return env in ("production", "prod")

    @property
    def jwt_secret_insecure(self) -> bool:
        return self.apex_jwt_secret == _DEFAULT_JWT_SECRET

    def allowed_origins_list(self) -> List[str]:
        raw = (self.apex_allowed_origins or "").strip()
        if not raw:
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    field_map = {
        "apex_env": "APEX_ENV",
        "apex_port": "APEX_PORT",
        "apex_reload": "APEX_RELOAD",
        "apex_jwt_secret": "APEX_JWT_SECRET",
        "apex_jwt_auth_enabled": "APEX_JWT_AUTH_ENABLED",
        "apex_allowed_origins": "APEX_ALLOWED_ORIGINS",
        "apex_agent_timeout_s": "APEX_AGENT_TIMEOUT_S",
        "apex_max_inflight_requests": "APEX_MAX_INFLIGHT_REQUESTS",
        "apex_max_inflight_per_user": "APEX_MAX_INFLIGHT_PER_USER",
    }
    kwargs = {}
    for attr, env_key in field_map.items():
        val = os.environ.get(env_key)
        if val is not None and str(val).strip() != "":
            if attr in (
                "apex_port",
                "apex_agent_timeout_s",
                "apex_max_inflight_requests",
                "apex_max_inflight_per_user",
            ):
                kwargs[attr] = int(val)
            else:
                kwargs[attr] = val
    return Settings(**kwargs)