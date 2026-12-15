"""Downloadable chat artifacts (Excel/PDF/PPT).

Persistence order on read: Redis -> local disk -> in-memory fallback.
Writes go to all available layers so downloads survive backend restarts.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import threading
import time
import uuid
from typing import Dict, Optional, Tuple

from apex_backend.core.logging.structured_logging import get_logger

logger = get_logger("apex.artifact_store")


def _artifact_ttl() -> float:
    return float(os.environ.get("APEX_ARTIFACT_TTL_SECONDS", str(24 * 3600)))

def _cache_dir() -> str:
    root = os.environ.get("APEX_ARTIFACT_CACHE_DIR", "").strip()
    if root:
        path = root
    else:
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "artifact_cache",
        )
    os.makedirs(path, exist_ok=True)
    return path

def _redis_key(download_id: str) -> str:
    return f"artifact:{download_id}"

def _disk_paths(download_id: str) -> Tuple[str, str]:
    base = _cache_dir()
    return (
        os.path.join(base, f"{download_id}.bin"),
        os.path.join(base, f"{download_id}.json"),
    )


class ArtifactStore:
    """Stores downloadable bytes keyed by download_id (default TTL 24h)."""

    def __init__(self, ttl_seconds: Optional[float] = None):
        ttl_seconds = ttl_seconds if ttl_seconds is not None else _artifact_ttl()
        self._store: Dict[str, Tuple[bytes, str, str, float]] = {}
        self._ttl = ttl_seconds
        self._lock = threading.Lock()

    def _redis(self):
        from apex_backend.redis_store import get_redis

        return get_redis()

    def _save_disk(self, download_id: str, data: bytes, filename: str, mime: str) -> None:
        bin_path, meta_path = _disk_paths(download_id)
        with open(bin_path, "wb") as f:
            f.write(data)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(
                {"filename": filename, "mime": mime, "created": time.time()},
                f,
            )

    def _load_disk(self, download_id: str) -> Optional[Tuple[bytes, str, str]]:
        bin_path, meta_path = _disk_paths(download_id)
        if not os.path.isfile(bin_path) or not os.path.isfile(meta_path):
            return None
        try:
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
            created = float(meta.get("created", 0))
            if created and time.time() - created > self._ttl:
                try:
                    os.remove(bin_path)
                    os.remove(meta_path)
                except OSError:
                    pass
                return None
            with open(bin_path, "rb") as f:
                data = f.read()
            filename = str(meta.get("filename") or "download.bin")
            mime = str(meta.get("mime") or "application/octet-stream")
            return data, filename, mime
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return None

    def save(self, data: bytes, filename: str) -> str:
        # Organisation policy: never offer a script / source-code file for download.
        from apex_backend.core import code_generation_policy as code_policy

        if code_policy.is_blocked_code_filename(filename):
            logger.warning("artifact refused by code-generation policy filename=%s", filename)
            raise ValueError("Script or source-code files cannot be offered for download.")
        download_id = uuid.uuid4().hex
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        ttl = int(self._ttl)

        saved_redis = False
        try:
            r = self._redis()
            key = _redis_key(download_id)
            pipe = r.pipeline()
            pipe.hset(key, "filename", filename)
            pipe.hset(key, "mime", mime)
            pipe.hset(key, "data_b64", base64.b64encode(data).decode("ascii"))
            pipe.hset(key, "created", str(time.time()))
            pipe.expire(key, ttl)
            pipe.execute()
            saved_redis = True
        except Exception as exc:
            logger.warning("artifact redis save failed (%s)", exc)

        try:
            self._save_disk(download_id, data, filename, mime)
        except Exception as exc:
            logger.warning("artifact disk save failed (%s)", exc)

        with self._lock:
            self._store[download_id] = (data, filename, mime, time.time())

        logger.info(
            "artifact saved id=%s filename=%s bytes=%s redis=%s",
            download_id,
            filename,
            len(data),
            saved_redis,
        )
        return download_id

    def get(self, download_id: str) -> Optional[Tuple[bytes, str, str]]:
        if not download_id:
            return None

        try:
            r = self._redis()
            raw = r.hgetall(_redis_key(download_id))
            if raw:
                data_b64 = raw.get("data_b64")
                filename = raw.get("filename")
                mime = raw.get("mime") or "application/octet-stream"
                if data_b64 and filename:
                    return base64.b64decode(data_b64), filename, mime
        except Exception as exc:
            logger.warning("artifact redis get failed (%s)", exc)

        disk_entry = self._load_disk(download_id)
        if disk_entry is not None:
            return disk_entry

        entry = self._store.get(download_id)
        if entry is None:
            logger.warning("artifact miss id=%s", download_id)
            return None
        data, filename, mime, created = entry
        if time.time() - created > self._ttl:
            with self._lock:
                self._store.pop(download_id, None)
            return None
        return data, filename, mime

    def cleanup(self):
        cutoff = time.time() - self._ttl
        with self._lock:
            expired = [k for k, v in self._store.items() if v[3] < cutoff]
            for k in expired:
                del self._store[k]


# Singleton
artifact_store = ArtifactStore()
