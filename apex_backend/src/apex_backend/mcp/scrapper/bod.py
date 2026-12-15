import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import requests

# ── Configuration (environment variables) ──────────────────────────────────────
# NSE_PROXY_HOST / NSE_PROXY_PORT  proxy for NSE access ("" for a direct connection)
# NSE_PROXY_FALLBACK_DIRECT        1 (default): if the proxy is unreachable, try a direct connection
# NSE_BOD_URL / NSE_KMP_URL        page URLs (override for a mirror or for tests)
# NSE_HTTP_CONNECT_TIMEOUT         seconds to establish a connection (default 8)
# NSE_HTTP_READ_TIMEOUT            seconds to read the page (default 30)
# NSE_MCP_CACHE_DIR                where the last successful result is kept (default <backend>/logs/mcp_cache)
# NSE_MCP_CACHE_TTL_HOURS          a cached result younger than this is served without a network call (default 12)
PROXY_HOST = os.environ.get("NSE_PROXY_HOST", "192.168.62.10")
PROXY_PORT = os.environ.get("NSE_PROXY_PORT", "8080")

BOD_URL = os.environ.get("NSE_BOD_URL", "https://www.nseindia.in/structure-and-key-personnel/board-of-directors")
KMP_URL = os.environ.get("NSE_KMP_URL", "https://www.nseindia.in/structure-and-key-personnel/list-of-KMPs")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _build_proxies() -> dict:
    """Build a requests-compatible proxies dict from the env-configured proxy.

    Returns an empty dict (direct connection) if the proxy is disabled by
    setting NSE_PROXY_HOST or NSE_PROXY_PORT to an empty string.
    """
    if not PROXY_HOST or not PROXY_PORT:
        return {}
    proxy_url = f"http://{PROXY_HOST}:{PROXY_PORT}"
    return {"http": proxy_url, "https": proxy_url}

# ── Logger setup for scrapper (bod.py) ──
# Share the same log directory and file as other MCP loggers
_scrapper_log_dir = Path(__file__).resolve().parents[4] / "logs"  # apex_backend/logs
_scrapper_log_dir.mkdir(exist_ok=True)
_scrapper_log_file = _scrapper_log_dir / "mcp_flow.log"

_scrapper_logger = logging.getLogger("apex.mcp.scrapper")
_scrapper_logger.setLevel(logging.DEBUG)
_scrapper_logger.propagate = False

# Console handler (DEBUG+) - use stderr to avoid interfering with MCP protocol on stdout
_scrapper_console_handler = logging.StreamHandler(sys.stderr)
_scrapper_console_handler.setLevel(logging.DEBUG)
_scrapper_console_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-SCRAPPER] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)


class UTF8Filter(logging.Filter):
    """Filter to ensure all log messages are UTF-8 compatible."""

    def filter(self, record):
        # Ensure message is a string
        if isinstance(record.msg, bytes):
            try:
                record.msg = record.msg.decode("utf-8", errors="replace")
            except Exception:
                record.msg = "[non-UTF-8 message]"
        # Ensure args are also converted
        if record.args:
            converted_args = []
            for arg in record.args:
                if isinstance(arg, bytes):
                    try:
                        converted_args.append(arg.decode("utf-8", errors="replace"))
                    except Exception:
                        converted_args.append("[non-UTF-8 value]")
                else:
                    converted_args.append(arg)
            record.args = tuple(converted_args)
        return True


_scrapper_console_handler.addFilter(UTF8Filter())
_scrapper_console_handler.setFormatter(_scrapper_console_fmt)
_scrapper_logger.addHandler(_scrapper_console_handler)

# File handler (DEBUG+) — shares the same file as other MCP loggers
_scrapper_file_handler = logging.FileHandler(_scrapper_log_file, mode="a", encoding="utf-8")
_scrapper_file_handler.setLevel(logging.DEBUG)
_scrapper_file_fmt = logging.Formatter(
    fmt="%(asctime)s %(levelname)s [%(name)s] [MCP-SCRAPPER] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
_scrapper_file_handler.setFormatter(_scrapper_file_fmt)
_scrapper_logger.addHandler(_scrapper_file_handler)
# ─────────────────────────────────────────────────────────────────────────────

_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://www.nseindia.in/",
}


def _fetch_html(url: str) -> str:
    """GET a page via the configured proxy; if the proxy itself is unreachable, optionally retry direct."""
    timeout = (_env_float("NSE_HTTP_CONNECT_TIMEOUT", 8), _env_float("NSE_HTTP_READ_TIMEOUT", 30))
    proxies = _build_proxies()
    attempts = [proxies]
    if proxies and os.environ.get("NSE_PROXY_FALLBACK_DIRECT", "1").strip().lower() not in ("0", "false", "no"):
        attempts.append({})
    last_exc = None
    for prx in attempts:
        _t0 = time.monotonic()
        _scrapper_logger.debug("SCRAPPER_HTTP: GET %s via %s", url, prx or "(direct)")
        try:
            response = requests.get(url, headers=_HEADERS, timeout=timeout, proxies=prx)
            _scrapper_logger.info(
                "SCRAPPER_HTTP: response status=%d elapsed=%.2fs content_length=%d",
                response.status_code, time.monotonic() - _t0, len(response.content),
            )
            response.raise_for_status()
            return response.text
        except requests.exceptions.ProxyError as e:
            last_exc = e
            _scrapper_logger.warning("SCRAPPER_HTTP: proxy unreachable after %.2fs: %s", time.monotonic() - _t0, e)
            continue  # next attempt: direct
        except requests.exceptions.RequestException as e:
            _scrapper_logger.error("SCRAPPER_HTTP_ERROR: request failed after %.2fs — type=%s msg=%s",
                                   time.monotonic() - _t0, type(e).__name__, str(e))
            raise
    raise last_exc  # every attempt hit a proxy error


# ── Cache of the last successful scrape (real data only; never invented) ──────────

def _cache_dir() -> Path:
    d = Path(os.environ.get("NSE_MCP_CACHE_DIR") or (Path(__file__).resolve().parents[4] / ".cache" / "mcp_cache"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_read(key: str):
    try:
        return json.loads((_cache_dir() / f"{key}.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def _cache_write(key: str, payload: dict) -> None:
    try:
        p = _cache_dir() / f"{key}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)
    except Exception as e:  # caching must never break the tool
        _scrapper_logger.warning("SCRAPPER_CACHE: write failed for %s: %s", key, e)


def _age_hours(iso_ts: str) -> float:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso_ts)).total_seconds() / 3600.0
    except Exception:
        return float("inf")


def fetch_with_cache(key: str, url: str, parse, items_key: str) -> dict:
    """Return {"source", "fetched_at", "stale", items_key: [...]}.

    Fresh cache → served directly. Otherwise scrape; on success the cache is refreshed. If the site
    cannot be reached, the last successful result is returned with ``stale: true`` and the error;
    with no cache at all the error is raised so the caller can report it.
    """
    ttl_h = _env_float("NSE_MCP_CACHE_TTL_HOURS", 12)
    cached = _cache_read(key)
    if cached and _age_hours(cached.get("fetched_at", "")) < ttl_h and cached.get(items_key):
        _scrapper_logger.info("SCRAPPER_CACHE: %s served from cache (fetched_at=%s)", key, cached.get("fetched_at"))
        return {**cached, "stale": False, "from_cache": True}
    try:
        items = parse(_fetch_html(url))
        if not items:
            raise ValueError(f"no entries found on {url} (page layout may have changed)")
        payload = {"source": url, "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   items_key: items}
        _cache_write(key, payload)
        return {**payload, "stale": False, "from_cache": False}
    except Exception as e:
        if cached and cached.get(items_key):
            _scrapper_logger.warning("SCRAPPER_CACHE: %s live fetch failed (%s); serving last good copy from %s",
                                     key, e, cached.get("fetched_at"))
            return {**cached, "stale": True, "from_cache": True,
                    "error": f"Live fetch failed: {type(e).__name__}"}
        raise


def parse_bod_html(html: str) -> list:
    """Board of Directors page → [{"name", "designation"}]."""
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select(".col-md-9.midContainer.staticConetnt figure.hoverable_img.evt_box")
    _scrapper_logger.info("SCRAPPER_SELECT: found %d director card(s)", len(cards))
    if not cards:
        _scrapper_logger.warning("SCRAPPER_SELECT: primary selector found nothing; trying figure.evt_box")
        cards = soup.select("figure.evt_box")
    directors = []
    for card in cards:
        name_tag = card.select_one(".evt_name h5")
        designation_tag = card.select_one(".evt_name p")
        name = name_tag.get_text(strip=True) if name_tag else None
        if not name:
            continue
        directors.append({
            "name": name,
            "designation": designation_tag.get_text(" ", strip=True) if designation_tag else None,
        })
    return directors


def parse_kmp_html(html: str) -> list:
    """List of KMPs page → [{"name", "designation"}] from the first table."""
    soup = BeautifulSoup(html, "html.parser")
    container = soup.select_one(".col-md-9.midContainer.staticConetnt") or soup
    tables = container.find_all("table")
    _scrapper_logger.info("SCRAPPER_SELECT: found %d table(s)", len(tables))
    if not tables:
        return []
    cxos = []
    rows = tables[0].select("tbody tr") or tables[0].find_all("tr")
    for row in rows:
        columns = row.find_all("td")
        if len(columns) >= 3:
            name = columns[1].get_text(" ", strip=True)
            if name:
                cxos.append({"name": name, "designation": columns[2].get_text(" ", strip=True)})
    return cxos


def get_nse_bod() -> dict:
    """NSE Board of Directors: {"source", "fetched_at", "stale", "directors": [...]}."""
    _scrapper_logger.info("SCRAPPER_START: get_nse_bod — fetching NSE Board of Directors")
    result = fetch_with_cache("nse_bod", BOD_URL, parse_bod_html, "directors")
    _scrapper_logger.info("SCRAPPER_COMPLETE: get_nse_bod returned %d director(s) (stale=%s)",
                          len(result.get("directors") or []), result.get("stale"))
    return result


def get_nse_cxos() -> dict:
    """NSE CXOs / Key Management Personnel: {"source", "fetched_at", "stale", "cxos": [...]}."""
    _scrapper_logger.info("SCRAPPER_START: get_nse_cxos — fetching NSE KMPs/CXOs")
    result = fetch_with_cache("nse_kmp", KMP_URL, parse_kmp_html, "cxos")
    _scrapper_logger.info("SCRAPPER_COMPLETE: get_nse_cxos returned %d CXO(s) (stale=%s)",
                          len(result.get("cxos") or []), result.get("stale"))
    return result


def main():
    _scrapper_logger.info("MAIN: running standalone test")
    directors = get_nse_bod()
    cxos = get_nse_cxos()
    _scrapper_logger.info("MAIN: directors=%s cxos=%s", str(directors)[:500], str(cxos)[:500])
    print("Name of directors\n", directors )
    print("\n Name of CXO's ", cxos)

if __name__ == "__main__":
    main()
