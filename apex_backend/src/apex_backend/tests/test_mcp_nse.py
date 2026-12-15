"""NSE MCP connector: scraper parsing, cache fallback, routing, and the full stdio round trip.

Runs offline: the end-to-end test serves NSE-shaped fixture pages from a local HTTP server
(placeholder names, not real NSE data) and points the scraper at it via NSE_* env variables,
which also proves those variables reach the MCP server subprocess.
"""

import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apex_backend" / "mcp"))  # makes `scrapper` importable

from scrapper import bod  # noqa: E402

BOD_HTML = """<html><body><div class="col-md-9 midContainer staticConetnt">
<figure class="hoverable_img evt_box"><div class="evt_name"><h5>Director One</h5><p>Chairperson, Public Interest Director</p></div></figure>
<figure class="hoverable_img evt_box"><div class="evt_name"><h5>Director Two</h5><p>Managing Director &amp; CEO</p></div></figure>
<figure class="hoverable_img evt_box"><div class="evt_name"><h5>Director Three</h5><p>Shareholder Director</p></div></figure>
</div></body></html>"""

KMP_HTML = """<html><body><div class="col-md-9 midContainer staticConetnt"><table><tbody>
<tr><td>1</td><td>Officer Alpha</td><td>Managing Director &amp; CEO</td></tr>
<tr><td>2</td><td>Officer Beta</td><td>Chief Financial Officer</td></tr>
<tr><td>3</td><td>Officer Gamma</td><td>Company Secretary</td></tr>
</tbody></table></div></body></html>"""


# ── parsing ─────────────────────────────────────────────────────────────────────
def test_parse_bod_html():
    people = bod.parse_bod_html(BOD_HTML)
    assert [p["name"] for p in people] == ["Director One", "Director Two", "Director Three"]
    assert people[1]["designation"] == "Managing Director & CEO"


def test_parse_kmp_html():
    people = bod.parse_kmp_html(KMP_HTML)
    assert people[1] == {"name": "Officer Beta", "designation": "Chief Financial Officer"}


def test_parsers_return_empty_for_unexpected_layout():
    assert bod.parse_bod_html("<html><body>maintenance</body></html>") == []
    assert bod.parse_kmp_html("<html><body>maintenance</body></html>") == []


# ── cache behaviour ─────────────────────────────────────────────────────────────
@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("NSE_MCP_CACHE_DIR", str(tmp_path))
    return tmp_path


def test_success_is_cached_and_failure_serves_last_good_copy(cache_dir, monkeypatch):
    monkeypatch.setattr(bod, "_fetch_html", lambda url: BOD_HTML)
    first = bod.fetch_with_cache("nse_bod", "http://x", bod.parse_bod_html, "directors")
    assert first["stale"] is False and len(first["directors"]) == 3
    assert (cache_dir / "nse_bod.json").exists()

    monkeypatch.setenv("NSE_MCP_CACHE_TTL_HOURS", "0")  # force a live attempt

    def boom(url):
        raise ConnectionError("proxy down")

    monkeypatch.setattr(bod, "_fetch_html", boom)
    second = bod.fetch_with_cache("nse_bod", "http://x", bod.parse_bod_html, "directors")
    assert second["stale"] is True
    assert [p["name"] for p in second["directors"]] == ["Director One", "Director Two", "Director Three"]
    assert second["fetched_at"] == first["fetched_at"]


def test_failure_without_cache_raises(cache_dir, monkeypatch):
    def boom(url):
        raise ConnectionError("proxy down")

    monkeypatch.setattr(bod, "_fetch_html", boom)
    with pytest.raises(ConnectionError):
        bod.fetch_with_cache("nse_kmp", "http://x", bod.parse_kmp_html, "cxos")


def test_empty_page_is_not_cached(cache_dir, monkeypatch):
    monkeypatch.setattr(bod, "_fetch_html", lambda url: "<html></html>")
    with pytest.raises(ValueError):
        bod.fetch_with_cache("nse_bod", "http://x", bod.parse_bod_html, "directors")
    assert not (cache_dir / "nse_bod.json").exists()


# ── routing ─────────────────────────────────────────────────────────────────────
from apex_backend.libs.agent import detect_nse_mcp_tools  # noqa: E402


@pytest.mark.parametrize("q,expected", [
    ("Who is the CEO of NSE?", ["get_nse_cxos"]),
    ("who is the MD & CEO of NSE", ["get_nse_cxos"]),
    ("list the KMPs of National Stock Exchange", ["get_nse_cxos"]),
    ("Who is the chief financial officer of NSE?", ["get_nse_cxos"]),
    ("NSE board of directors", ["get_nse_bod"]),
    ("who is the chairman of NSE", ["get_nse_bod"]),
    ("Who is the managing director of NSE?", ["get_nse_cxos"]),
    ("Who are NSE's chairman and CEO?", ["get_nse_cxos", "get_nse_bod"]),
])
def test_detects_nse_people_questions(q, expected):
    assert detect_nse_mcp_tools(q) == expected


@pytest.mark.parametrize("q", [
    "who is the CEO of Infosys",
    "what is the NSE market timing",
    "explain the board of directors of a company",
    "summarise the board section in this document about NSE",
    "hello",
])
def test_ignores_other_questions(q):
    assert detect_nse_mcp_tools(q) == []


# ── end to end over MCP stdio, against a local fixture site ─────────────────────
class _Site(BaseHTTPRequestHandler):
    def do_GET(self):
        body = {"/bod": BOD_HTML, "/kmp": KMP_HTML}.get(self.path)
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write((body or "").encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def fixture_site(tmp_path, monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("NSE_BOD_URL", base + "/bod")
    monkeypatch.setenv("NSE_KMP_URL", base + "/kmp")
    monkeypatch.setenv("NSE_PROXY_HOST", "")  # direct to the local site
    monkeypatch.setenv("NSE_MCP_CACHE_DIR", str(tmp_path))
    yield srv
    srv.shutdown()


def test_agent_tool_round_trip_over_mcp(fixture_site, monkeypatch):
    from apex_backend.libs.tools import FileStore, get_nse_bod, get_nse_cxos

    out = get_nse_cxos({}, FileStore())
    assert "| 2 | Officer Beta | Chief Financial Officer |" in out, out
    assert "[ERROR]" not in out

    out = get_nse_bod({}, FileStore())
    assert "Director One" in out and "Chairperson" in out

    # site goes away → last good copy, clearly marked
    fixture_site.shutdown()
    monkeypatch.setenv("NSE_MCP_CACHE_TTL_HOURS", "0")
    monkeypatch.setenv("NSE_HTTP_CONNECT_TIMEOUT", "2")
    out = get_nse_bod({}, FileStore())
    assert "Director One" in out and "most recent successfully fetched copy" in out


def test_unreachable_with_no_cache_gives_clear_error(tmp_path, monkeypatch):
    from apex_backend.libs.tools import FileStore, get_nse_cxos

    monkeypatch.setenv("NSE_KMP_URL", "http://127.0.0.1:9/kmp")  # nothing listens on port 9
    monkeypatch.setenv("NSE_PROXY_HOST", "")
    monkeypatch.setenv("NSE_MCP_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("NSE_HTTP_CONNECT_TIMEOUT", "2")
    out = get_nse_cxos({}, FileStore())
    assert out.startswith("[ERROR] Live NSE data is unavailable")
    assert "Do not answer from memory" in out


def test_mcp_server_lists_its_tools():
    from apex_backend.mcp.mcp_client import list_nse_tools

    names = {t["name"] for t in list_nse_tools()}
    assert {"get_nse_bod", "get_nse_cxos"} <= names


def test_status_endpoint_reads_the_same_cache_the_scraper_writes(tmp_path, monkeypatch):
    """Regression: /mcp/tools must look where scrapper/bod.py writes (both with and without env)."""
    import json as _json

    from apex_backend import routes_mcp

    monkeypatch.delenv("NSE_MCP_CACHE_DIR", raising=False)
    assert Path(bod._cache_dir()).resolve() == (Path(routes_mcp.__file__).resolve().parent / "logs" / "mcp_cache")

    monkeypatch.setenv("NSE_MCP_CACHE_DIR", str(tmp_path))
    (tmp_path / "nse_bod.json").write_text(
        _json.dumps({"fetched_at": "2026-01-01T00:00:00+00:00", "directors": [{"name": "A"}, {"name": "B"}]}),
        encoding="utf-8",
    )
    assert routes_mcp._cache_info("nse_bod", "directors") == {
        "last_fetched_at": "2026-01-01T00:00:00+00:00", "cached_entries": 2,
    }
