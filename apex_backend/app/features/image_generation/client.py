"""Text-to-image (OpenAI-compatible POST or Pollinations GET for local dev)."""

from __future__ import annotations

import base64
import os
from typing import Any
from urllib.parse import quote

import httpx


def stub_enabled() -> bool:
    v = (os.environ.get("IMAGE_GEN_STUB") or "").strip().lower()
    return v in ("1", "true", "yes", "on")


def provider() -> str:
    raw = (os.environ.get("IMAGE_GEN_PROVIDER") or "").strip().lower()
    if raw in ("pollinations", "polli"):
        return "pollinations"
    url = (
        os.environ.get("IMAGE_GEN_API_URL")
        or os.environ.get("IMAGE_GEN_ENDPOINT")
        or ""
    ).strip().lower()
    if "pollinations.ai" in url:
        return "pollinations"
    return raw or "openai"


def _parse_size(size: str) -> tuple[int, int]:
    if "x" in (size or "").lower():
        try:
            w, h = size.lower().split("x", 1)
            return max(64, min(int(w), 2048)), max(64, min(int(h), 2048))
        except ValueError:
            pass
    return 1024, 1024


def _stub_image(_prompt: str, size: str) -> dict[str, Any]:
    """Offline placeholder for local UI tests (no external API — not text-to-image)."""
    w, h = _parse_size(size)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">'
        f'<rect width="100%" height="100%" fill="#1e1b4b"/>'
        f'<rect x="8%" y="20%" width="84%" height="60%" rx="12" fill="#312B8B" stroke="#818cf8" stroke-width="2"/>'
        f'<text x="50%" y="38%" fill="white" font-family="system-ui,sans-serif" font-size="20" '
        f'font-weight="600" text-anchor="middle">Stub mode</text>'
        f'<text x="50%" y="48%" fill="#c7d2fe" font-family="system-ui,sans-serif" font-size="14" '
        f'text-anchor="middle">No AI — your prompt is not drawn as a picture.</text>'
        f'<text x="50%" y="60%" fill="#a5b4fc" font-family="system-ui,sans-serif" font-size="12" '
        f'text-anchor="middle">Set IMAGE_GEN_STUB=0 and add API keys in llm.env</text>'
        f'<text x="50%" y="70%" fill="#a5b4fc" font-family="system-ui,sans-serif" font-size="12" '
        f'text-anchor="middle">for real images (people, scenes, etc.).</text></svg>'
    )
    return {
        "success": True,
        "stub": True,
        "model": "stub",
        "image_b64": base64.b64encode(svg.encode("utf-8")).decode("ascii"),
        "image_format": "svg",
    }


def _settings() -> tuple[str, str, str]:
    url = (
        os.environ.get("IMAGE_GEN_API_URL")
        or os.environ.get("IMAGE_GEN_ENDPOINT")
        or ""
    ).strip()
    key = (os.environ.get("IMAGE_GEN_API_KEY") or "").strip()
    default_model = "flux" if provider() == "pollinations" else "dall-e-3"
    model = (os.environ.get("IMAGE_GEN_MODEL") or default_model).strip()
    return url, key, model


def has_api_key() -> bool:
    return bool((_settings()[1] or "").strip())


def is_configured() -> bool:
    if stub_enabled():
        return True
    if provider() == "pollinations":
        return has_api_key()
    url, key, _ = _settings()
    return bool(url and key)


def needs_api_key() -> bool:
    return not stub_enabled() and provider() == "pollinations" and not has_api_key()


def resolve_images_url(api_url: str) -> str:
    base = api_url.rstrip("/")
    lower = base.lower()
    if "images/generations" in lower or "/images/" in lower:
        return base
    return f"{base}/v1/images/generations"


def _pollinations_base(url: str) -> str:
    base = (url or "https://gen.pollinations.ai").rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    return base


def _pollinations_post(prompt: str, size: str, n: int) -> dict[str, Any]:
    url, key, model = _settings()
    if not key:
        return {
            "success": False,
            "error": (
                "Pollinations requires a free API key. Create one at https://enter.pollinations.ai "
                "and set IMAGE_GEN_API_KEY=sk_... in llm.env, then restart the backend."
            ),
        }
    w, h = _parse_size(size)
    base = _pollinations_base(url or "https://gen.pollinations.ai")
    endpoint = f"{base}/v1/images/generations"
    timeout = httpx.Timeout(15.0, read=float(os.environ.get("IMAGE_GEN_READ_TIMEOUT", "180")))
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "n": max(1, min(int(n), 1)),
        "size": f"{w}x{h}",
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.post(endpoint, json=payload, headers=headers)
    except httpx.TimeoutException:
        return {"success": False, "error": "Image generation timed out. Try again or increase IMAGE_GEN_READ_TIMEOUT."}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Could not reach Pollinations: {exc}"}

    if resp.status_code >= 400:
        detail = resp.text.strip()[:500] or resp.reason_phrase
        return {"success": False, "error": f"Pollinations returned {resp.status_code}: {detail}"}

    ctype = (resp.headers.get("content-type") or "").lower()
    if "image/" in ctype and "json" not in ctype:
        img_fmt = "png" if "png" in ctype else "jpeg" if "jpeg" in ctype else "webp"
        content = resp.content
        if content and len(content) >= 100:
            return {
                "success": True,
                "model": model,
                "provider": "pollinations",
                "image_b64": base64.b64encode(content).decode("ascii"),
                "image_format": img_fmt,
            }

    try:
        data = resp.json()
    except ValueError:
        return {"success": False, "error": "Pollinations returned an unexpected response."}

    items = data.get("data") if isinstance(data, dict) else None
    if isinstance(items, list) and items and isinstance(items[0], dict):
        first = items[0]
        out: dict[str, Any] = {"success": True, "model": model, "provider": "pollinations"}
        if first.get("url"):
            out["image_url"] = first["url"]
        if first.get("b64_json"):
            out["image_b64"] = first["b64_json"]
            out["image_format"] = "png"
        if out.get("image_url") or out.get("image_b64"):
            return out

    # Fallback: simple GET image endpoint (same key)
    path = f"{base}/image/{quote(prompt, safe='')}"
    params = {"model": model, "width": str(w), "height": str(h)}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(path, params=params, headers=headers)
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Pollinations fallback failed: {exc}"}
    if resp.status_code >= 400:
        detail = resp.text.strip()[:500] or resp.reason_phrase
        return {"success": False, "error": f"Pollinations returned {resp.status_code}: {detail}"}
    content = resp.content
    if not content or len(content) < 100:
        return {"success": False, "error": "Pollinations returned an empty image."}
    img_fmt = "jpeg"
    if "png" in (resp.headers.get("content-type") or "").lower():
        img_fmt = "png"
    return {
        "success": True,
        "model": model,
        "provider": "pollinations",
        "image_b64": base64.b64encode(content).decode("ascii"),
        "image_format": img_fmt,
    }


def _openai_compatible_post(prompt: str, size: str, n: int) -> dict[str, Any]:
    url, key, model = _settings()
    if not url or not key:
        return {
            "success": False,
            "error": "Set IMAGE_GEN_API_URL and IMAGE_GEN_API_KEY in llm.env (or IMAGE_GEN_PROVIDER=pollinations).",
        }

    endpoint = resolve_images_url(url)
    timeout = httpx.Timeout(15.0, read=float(os.environ.get("IMAGE_GEN_READ_TIMEOUT", "120")))

    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "n": max(1, min(int(n), 4)),
        "size": size or "1024x1024",
    }

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(endpoint, json=payload, headers=headers)
    except httpx.TimeoutException:
        return {"success": False, "error": "Image generation timed out. Try again or increase IMAGE_GEN_READ_TIMEOUT."}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Could not reach image API: {exc}"}

    if resp.status_code >= 400:
        detail = resp.text.strip()[:500] or resp.reason_phrase
        return {"success": False, "error": f"Image API returned {resp.status_code}: {detail}"}

    try:
        data = resp.json()
    except ValueError:
        return {"success": False, "error": "Image API returned a non-JSON response."}

    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        return {"success": False, "error": "Image API returned no image data."}

    first = items[0] if isinstance(items[0], dict) else {}
    image_url = first.get("url")
    image_b64 = first.get("b64_json")
    if not image_url and not image_b64:
        return {"success": False, "error": "Image API response did not include url or b64_json."}

    out: dict[str, Any] = {"success": True, "model": model, "provider": "openai"}
    if image_url:
        out["image_url"] = image_url
    if image_b64:
        out["image_b64"] = image_b64
        out.setdefault("image_format", "png")
    return out


def generate_image_sync(
    prompt: str,
    *,
    size: str = "1024x1024",
    n: int = 1,
) -> dict[str, Any]:
    """Returns { success, image_url?, image_b64?, image_format?, error? }."""
    prompt = (prompt or "").strip()
    if not prompt:
        return {"success": False, "error": "Prompt is required."}

    if stub_enabled():
        return _stub_image(prompt, size)

    if provider() == "pollinations":
        return _pollinations_post(prompt, size, n)

    return _openai_compatible_post(prompt, size, n)