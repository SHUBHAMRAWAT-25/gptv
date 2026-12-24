"""Text-to-image for the welcome-screen Image generation feature (secrets stay server-side)."""

from __future__ import annotations

import asyncio
import os
from urllib.parse import urlparse

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.features.image_generation.client import (
    generate_image_sync,
    has_api_key,
    is_configured,
    needs_api_key,
    stub_enabled,
    provider,
)

router = APIRouter(tags=["image-generation"])


class GenerateImageBody(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    size: str = Field(default="1024x1024", max_length=32)


def _env_file_value(path: str, key: str) -> str:
    """Value of ``key`` in a dotenv-style file ('' when absent/empty/unreadable)."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("export "):
                    line = line[7:].strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                if k.strip() == key:
                    v = v.split(" #", 1)[0].strip().strip("'\"").strip()
                    if v:
                        return v
    except OSError:
        pass
    return ""


def _redirect_url_raw() -> str:
    """IMAGE_GEN_REDIRECT_URL, read fresh on every call so an edit needs no restart."""
    return live_env_value("IMAGE_GEN_REDIRECT_URL")


def live_env_value(key: str) -> str:
    """Value of ``key``, read fresh on every call so an edit needs no restart.

    Looked up in: APEX_ENV_FILE (if set), ``llm.env``, ``.env`` (both in the backend
    folder), then the process environment. The first non-empty value wins.
    """
    try:
        from app.shared.paths import repo_root

        root = str(repo_root())
    except Exception:
        root = os.getcwd()
    files = []
    explicit = (os.environ.get("APEX_ENV_FILE") or os.environ.get("MONOREPO_ENV_FILE") or "").strip()
    if explicit:
        files.append(explicit if os.path.isabs(explicit) else os.path.join(os.getcwd(), explicit))
    files += [os.path.join(root, "llm.env"), os.path.join(root, ".env")]
    for path in files:
        value = _env_file_value(path, key)
        if value:
            return value
    return (os.environ.get(key) or "").strip().strip("'\"")


def _redirect_url() -> str | None:
    """IMAGE_GEN_REDIRECT_URL: when set, the Image generation bubble opens this link instead of the pop-up."""
    raw = _redirect_url_raw()
    if not raw:
        return None
    if "://" not in raw:
        raw = "https://" + raw
    p = urlparse(raw)
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    return raw


@router.get("/image-generation/status")
async def image_generation_status():
    return {
        "success": True,
        "configured": is_configured(),
        "stub": stub_enabled(),
        "provider": provider() if not stub_enabled() else "stub",
        "needs_api_key": needs_api_key(),
        "api_key_set": has_api_key(),
        "redirect_url": _redirect_url(),
        "sso": _sso_ready(),
    }


def _sso_ready() -> bool:
    """True when the bubble should sign in to Image Studio via POST /image-generation/launch."""
    try:
        from app.features.image_studio_sso import sso_ready

        return sso_ready()
    except Exception:
        return False


@router.post("/image-generation/generate")
async def image_generation_generate(body: GenerateImageBody):
    if not is_configured():
        return {
            "success": False,
            "configured": False,
            "error": "Image generation is not configured. Set IMAGE_GEN_API_URL and IMAGE_GEN_API_KEY in llm.env.",
        }
    result = await asyncio.to_thread(
        generate_image_sync,
        body.prompt,
        size=body.size,
    )
    result["configured"] = True
    return result