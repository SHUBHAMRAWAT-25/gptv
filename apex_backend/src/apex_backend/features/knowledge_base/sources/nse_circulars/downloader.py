"""
Safe download of circular files and in-memory ZIP reading.

* Only hosts under ``KNOWLEDGE_BASE_NSE_ALLOWED_DOMAINS`` (default nseindia.com, nseindia.in),
  checked on the first URL and on every redirect hop (redirects are followed manually).
* Size capped at ``KNOWLEDGE_BASE_MAX_DOWNLOAD_MB`` while streaming.
* ZIPs are read in memory (nothing is written to disk, so no path traversal), with limits on
  member count, per-member size, total uncompressed size and compression ratio.
"""

from __future__ import annotations

import io
import posixpath
import zipfile
from typing import List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlparse

import httpx

from ...config import KnowledgeBaseSettings

_MAX_REDIRECTS = 5
_ZIP_MAX_MEMBERS = 200
_ZIP_MAX_MEMBER_BYTES = 50 * 1024 * 1024
_ZIP_MAX_TOTAL_BYTES = 200 * 1024 * 1024
_ZIP_MAX_RATIO = 200
_ZIP_EXTENSIONS = (".pdf", ".xlsx", ".xls", ".xlsm", ".csv", ".docx", ".txt")


class DownloadError(RuntimeError):
    pass


def is_allowed_url(url: str, allowed_domains: Sequence[str]) -> bool:
    try:
        u = urlparse(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host:
        return False
    return any(host == d or host.endswith("." + d) for d in allowed_domains)


def download(url: str, settings: KnowledgeBaseSettings, client: Optional[httpx.Client] = None) -> bytes:
    own = client is None
    client = client or httpx.Client(
        timeout=settings.request_timeout_s,
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) APEX-knowledge-base/1.0"},
        proxy=settings.nse_proxy_url or None,
    )
    limit = int(settings.max_download_mb * 1024 * 1024)
    try:
        current = url
        for _ in range(_MAX_REDIRECTS + 1):
            if not is_allowed_url(current, settings.allowed_domains):
                raise DownloadError("download host is not on the NSE allowlist")
            with client.stream("GET", current, follow_redirects=False) as r:
                if r.status_code in (301, 302, 303, 307, 308):
                    loc = r.headers.get("location")
                    if not loc:
                        raise DownloadError("redirect without a location")
                    current = urljoin(current, loc)
                    continue
                if r.status_code != 200:
                    raise DownloadError(f"download failed: HTTP {r.status_code}")
                declared = r.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > limit:
                    raise DownloadError("file exceeds KNOWLEDGE_BASE_MAX_DOWNLOAD_MB")
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > limit:
                        raise DownloadError("file exceeds KNOWLEDGE_BASE_MAX_DOWNLOAD_MB")
                if not buf:
                    raise DownloadError("empty file")
                return bytes(buf)
        raise DownloadError("too many redirects")
    except httpx.HTTPError as exc:
        raise DownloadError(f"download failed: {type(exc).__name__}") from exc
    finally:
        if own:
            client.close()


def read_zip_members(data: bytes) -> List[Tuple[str, bytes]]:
    """Supported files inside a ZIP as (base name, bytes), in archive order. Nested ZIPs are skipped."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise DownloadError("not a valid ZIP file") from exc
    out: List[Tuple[str, bytes]] = []
    total = 0
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > _ZIP_MAX_MEMBERS:
            raise DownloadError("ZIP has too many files")
        for info in infos:
            name = info.filename.replace("\\", "/")
            base = posixpath.basename(name)
            if not base or name.startswith("__MACOSX/") or base.startswith((".", "._")):
                continue
            if not base.lower().endswith(_ZIP_EXTENSIONS):
                continue
            if info.file_size > _ZIP_MAX_MEMBER_BYTES:
                raise DownloadError("ZIP member too large")
            if info.compress_size and info.file_size / max(1, info.compress_size) > _ZIP_MAX_RATIO:
                raise DownloadError("ZIP member compression ratio too high")
            total += info.file_size
            if total > _ZIP_MAX_TOTAL_BYTES:
                raise DownloadError("ZIP too large when uncompressed")
            content = zf.read(info)
            if len(content) > _ZIP_MAX_MEMBER_BYTES:
                raise DownloadError("ZIP member too large")
            out.append((base, content))
    return out
