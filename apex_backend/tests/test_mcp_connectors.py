"""User-added MCP connectors: URL policy, add/discover/remove, auth, per-user isolation, chat routing.

A real MCP server (FastMCP, Streamable HTTP) runs in-process on a free localhost port.
"""

import socket
import threading
import time

import pytest
import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.features.mcp import registry, remote
from app.features.mcp.remote import ConnectorError


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _make_app(token: str = ""):
    mcp = FastMCP("Test Tools")

    @mcp.tool()
    def add(a: float, b: float) -> float:
        """Add two numbers."""
        return a + b

    @mcp.tool()
    def greet(name: str) -> str:
        """Greet someone by name."""
        return f"Hello, {name}!"

    app = mcp.streamable_http_app()
    if token:
        class _Auth(BaseHTTPMiddleware):
            async def dispatch(self, request, call_next):
                if request.headers.get("authorization") != f"Bearer {token}":
                    return JSONResponse({"error": "unauthorized"}, status_code=401)
                return await call_next(request)

        app.add_middleware(_Auth)
    return app


def _serve(app):
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    return server, f"http://127.0.0.1:{port}/mcp"


@pytest.fixture(scope="module")
def mcp_url():
    server, url = _serve(_make_app())
    yield url
    server.should_exit = True


@pytest.fixture(scope="module")
def secured_url():
    server, url = _serve(_make_app(token="s3cret"))
    yield url
    server.should_exit = True


@pytest.fixture(autouse=True)
def isolated_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_MCP_REGISTRY_PATH", str(tmp_path / "connectors.json"))
    monkeypatch.setenv("APEX_MCP_ALLOW_HTTP", "1")


# ── URL policy ──────────────────────────────────────────────────────────────────
def _fake_dns(monkeypatch, mapping):
    """Resolve hostnames from `mapping` (offline-safe); IP literals resolve to themselves."""
    def fake(host, port, *a, **k):
        ip = mapping.get(host, host)
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return [(fam, socket.SOCK_STREAM, 6, "", (ip, port))]
    monkeypatch.setattr(remote.socket, "getaddrinfo", fake)


@pytest.mark.parametrize("url", [
    "http://10.10.1.25:8000/mcp",          # NSE department server on an internal IP
    "http://172.20.5.9/sse",
    "http://192.168.62.40:9000/mcp",
    "http://127.0.0.1:8765/mcp",
    "https://10.10.1.25:8443/mcp",
    "http://mcp.dept.nse.internal:8000/mcp",  # internal hostname resolving to a private IP
])
def test_internal_addresses_allowed_over_http(url, monkeypatch):
    monkeypatch.setenv("APEX_MCP_ALLOW_HTTP", "0")
    _fake_dns(monkeypatch, {"mcp.dept.nse.internal": "10.20.30.40"})
    assert remote.validate_url(url) == url


def test_public_address_needs_https(monkeypatch):
    monkeypatch.setenv("APEX_MCP_ALLOW_HTTP", "0")
    _fake_dns(monkeypatch, {"public.example.com": "8.8.8.8"})
    with pytest.raises(ConnectorError, match="https"):
        remote.validate_url("http://public.example.com/mcp")
    assert remote.validate_url("https://public.example.com/mcp")
    monkeypatch.setenv("APEX_MCP_ALLOW_HTTP", "1")
    assert remote.validate_url("http://public.example.com/mcp")


def test_allowed_networks_restrict_connectors(monkeypatch):
    _fake_dns(monkeypatch, {})
    monkeypatch.setenv("APEX_MCP_ALLOWED_NETWORKS", "10.0.0.0/8, 192.168.62.0/24")
    assert remote.validate_url("http://10.1.2.3:8000/mcp")
    assert remote.validate_url("http://192.168.62.40/mcp")
    with pytest.raises(ConnectorError, match="outside the networks"):
        remote.validate_url("http://172.16.0.5/mcp")


def test_http_client_defaults_for_internal_servers(monkeypatch, tmp_path):
    monkeypatch.delenv("APEX_MCP_USE_ENV_PROXY", raising=False)
    monkeypatch.delenv("APEX_MCP_CA_BUNDLE", raising=False)
    monkeypatch.delenv("APEX_MCP_TLS_VERIFY", raising=False)
    assert remote._ssl_verify() is True
    client = remote._client_factory()
    assert client.trust_env is False  # HTTP(S)_PROXY env vars are ignored → internal IPs reached directly
    monkeypatch.setenv("APEX_MCP_USE_ENV_PROXY", "1")
    assert remote._client_factory().trust_env is True
    monkeypatch.setenv("APEX_MCP_TLS_VERIFY", "0")
    assert remote._ssl_verify() is False
    import ssl
    import certifi
    monkeypatch.setenv("APEX_MCP_CA_BUNDLE", certifi.where())  # any valid CA file
    assert isinstance(remote._ssl_verify(), ssl.SSLContext)


@pytest.mark.parametrize("url", ["http://169.254.169.254/latest/meta-data", "ftp://x/mcp", "not a url",
                                 "https://user:pw@localhost/mcp"])
def test_bad_urls_rejected(url):
    with pytest.raises(ConnectorError):
        remote.validate_url(url)


# ── add / discover / list / remove ──────────────────────────────────────────────
def test_add_discovers_tools_and_hides_token(mcp_url):
    c = registry.add_connector("alice", "Calc Server", mcp_url, token="tok")
    assert {t["name"] for t in c["tools"]} == {"add", "greet"}
    assert c["transport"] == "streamable_http" and c["slug"] == "calc_server"
    view = registry.public_view(registry.list_connectors("alice")[0])
    assert "token" not in view and view["has_token"] is True


def test_duplicate_name_and_url_rejected(mcp_url):
    registry.add_connector("alice", "Calc", mcp_url)
    with pytest.raises(ConnectorError, match="named"):
        registry.add_connector("alice", "calc", mcp_url + "?x=1")
    with pytest.raises(ConnectorError, match="URL"):
        registry.add_connector("alice", "Other", mcp_url)


def test_unreachable_server_is_reported_and_not_saved():
    with pytest.raises(ConnectorError, match="connect"):
        registry.add_connector("alice", "Dead", f"http://127.0.0.1:{_free_port()}/mcp")
    assert registry.list_connectors("alice") == []


def test_token_required_server(secured_url):
    with pytest.raises(ConnectorError, match="token"):
        registry.add_connector("alice", "Secured", secured_url)
    c = registry.add_connector("alice", "Secured", secured_url, token="s3cret")
    assert {t["name"] for t in c["tools"]} == {"add", "greet"}


def test_remove_enable_refresh(mcp_url):
    c = registry.add_connector("alice", "Calc", mcp_url)
    assert registry.set_enabled("alice", c["id"], False)["enabled"] is False
    assert registry.tool_defs_for_user("alice") == {}  # disabled → no tools in chat
    registry.set_enabled("alice", c["id"], True)
    assert registry.refresh_connector("alice", c["id"])["status"] == "ok"
    registry.remove_connector("alice", c["id"])
    assert registry.list_connectors("alice") == []


# ── chat integration ────────────────────────────────────────────────────────────
def test_tools_are_per_user_and_callable(mcp_url):
    registry.add_connector("alice", "Calc", mcp_url)
    alice = registry.tool_defs_for_user("alice")
    assert set(alice) == {"calc__add", "calc__greet"}
    assert registry.tool_defs_for_user("bob") == {}
    assert alice["calc__add"].function({"a": 2, "b": 3}, None) == "5.0"
    assert "a" in alice["calc__add"].parameters and "required" in alice["calc__add"].parameters["a"]


def test_agent_routes_mention_to_connector(mcp_url, monkeypatch):
    import app.features.chat.agent as ua
    from app.features.chat.tools import FileStore, get_enabled_tools

    registry.add_connector("alice", "Calc", mcp_url)
    store = FileStore()
    store.remote_mcp_tools = registry.tool_defs_for_user("alice")
    assert "calc__add" in {t.name for t in get_enabled_tools(store)}
    assert ua.detect_connector_mention("@calc what is 2 plus 3", store) == "calc"
    assert ua.detect_connector_mention("ask Calc to add 2 and 3", store) == "calc"
    assert ua.detect_connector_mention("calculate my tax", store) is None

    # the LLM picks the tool (string args are coerced to the schema's number type)
    monkeypatch.setattr(ua, "chat", lambda *a, **k: 'Sure: {"tool": "add", "args": {"a": "2", "b": 3}}')
    seen = {}

    def fake_direct_chat(q, hist, stream_callback=None, callbacks=None, intent_system=None, **kw):
        seen["intent"] = intent_system
        seen["followups"] = kw.get("generate_followups")
        return {"answer": "2 plus 3 is 5.", "tool_calls": []}

    monkeypatch.setattr(ua, "run_direct_chat", fake_direct_chat)
    out = ua.run_agent("@calc what is 2 plus 3", store, [])
    assert out["tool_calls"] == [{"tool": "calc__add", "args": {"a": 2.0, "b": 3.0}}]
    assert "5.0" in seen["intent"] and "ONLY this result" in seen["intent"]
    assert seen["followups"] is False  # no extra LLM call after a connector answer


def test_agent_asks_for_missing_arguments(mcp_url, monkeypatch):
    import app.features.chat.agent as ua
    from app.features.chat.tools import FileStore

    registry.add_connector("alice", "Calc", mcp_url)
    store = FileStore()
    store.remote_mcp_tools = registry.tool_defs_for_user("alice")
    monkeypatch.setattr(ua, "chat", lambda *a, **k: '{"tool": "add", "args": {}}')
    out = ua.run_agent("@calc add some numbers", store, [])
    assert "I need: a, b" in out["answer"] and out["tool_calls"] == []


def test_single_missing_text_argument_is_filled_from_the_question(mcp_url, monkeypatch):
    import app.features.chat.agent as ua
    from app.features.chat.tools import FileStore

    registry.add_connector("alice", "Calc", mcp_url)
    store = FileStore()
    store.remote_mcp_tools = registry.tool_defs_for_user("alice")
    monkeypatch.setattr(ua, "chat", lambda *a, **k: "no json here")  # model output unusable
    monkeypatch.setattr(ua, "run_direct_chat", lambda *a, **k: {"answer": "ok", "tool_calls": []})
    out = ua.run_agent("@calc greet Priya", store, [])
    assert out["tool_calls"] == [{"tool": "calc__greet", "args": {"name": "greet Priya"}}]


def test_ranking_prefers_matching_tool():
    import app.features.chat.agent as ua
    from app.features.chat.tools import ToolDef

    def td(name, desc):
        t = ToolDef(name=f"hf__{name}", category="mcp", description=f"[x] {desc}", parameters={}, function=None)
        t.connector = {"tool": name, "input_schema": {}, "name": "HF", "slug": "hf"}
        return t

    tools = [td("hf_whoami", "Hugging Face tools are being used by the authenticated user"),
             td("model_search", "Find machine learning models hosted on the hub by task or keyword"),
             td("paper_search", "Find research papers"), td("space_search", "Find demo spaces")]
    ranked = ua._rank_tools("find a model for sentiment analysis", tools)
    assert ranked[0][1].connector["tool"] == "model_search"


def test_switching_mcp_off_disables_everything(mcp_url, monkeypatch):
    import app.features.chat.agent as ua
    from app.features.chat.tools import FileStore, get_enabled_tools, run_tool

    registry.add_connector("alice", "Calc", mcp_url)
    assert registry.get_mcp_enabled("alice") is True
    registry.set_mcp_enabled("alice", False)
    assert registry.get_mcp_enabled("alice") is False and registry.get_mcp_enabled("bob") is True

    store = FileStore()
    store.mcp_disabled = True
    store.remote_mcp_tools = registry.tool_defs_for_user("alice")  # even if loaded, they must not be used
    names = {t.name for t in get_enabled_tools(store)}
    assert not any(n.startswith("calc__") for n in names)
    assert "get_nse_bod" not in names and "get_nse_cxos" not in names
    assert run_tool("calc__add", {"a": 1, "b": 2}, store).startswith("[ERROR]")
    assert run_tool("get_nse_cxos", {}, store).startswith("[ERROR]")

    called = {}
    monkeypatch.setattr(ua, "_answer_with_connector", lambda *a, **k: called.setdefault("connector", True))
    monkeypatch.setattr(ua, "_answer_with_mcp_tools", lambda *a, **k: called.setdefault("nse", True))
    monkeypatch.setattr(ua, "run_direct_chat", lambda *a, **k: {"answer": "normal chat", "tool_calls": []})
    monkeypatch.setattr(ua, "is_general_query", lambda q, s: "general")
    assert ua.run_agent("@calc add 1 and 2", store, [])["answer"] == "normal chat"
    assert ua.run_agent("Who is the CEO of NSE?", store, [])["answer"] == "normal chat"
    assert called == {}


def test_reserved_settings_key_is_not_a_user():
    with pytest.raises(ConnectorError):
        registry.list_connectors("__settings__")


def test_agent_reports_connector_failure(mcp_url, monkeypatch):
    import app.features.chat.agent as ua
    from app.features.chat.tools import FileStore

    c = registry.add_connector("alice", "Calc", mcp_url)
    store = FileStore()
    store.remote_mcp_tools = registry.tool_defs_for_user("alice")
    # server moved away after it was added
    for td in store.remote_mcp_tools.values():
        orig = td.function
        td.function = lambda args, s, _o=orig: "[ERROR] Calc: Could not connect to the MCP server. Do not answer from memory."
    monkeypatch.setattr(ua, "chat", lambda *a, **k: '{"tool": "add", "args": {"a": 1, "b": 1}}')
    out = ua.run_agent("@calc add 1 and 1", store, [])
    assert "couldn't get a result" in out["answer"] and "Could not connect" in out["answer"]


# ── routing precision & loop guard ──────────────────────────────────────────────
@pytest.mark.parametrize("q,expected", [
    ("Who is the CEO of NSE?", True),
    ("NSE board of directors", True),
    ("list the kmps", True),
    ("who is the md of the exchange", True),
    ("trading holidays this year", True),
    ("@huggingface find a model for sentiment analysis", False),
    ("write a command to list files", False),
    ("use this body of text", False),
    ("explain project management basics", False),
    ("who is the CEO of Infosys", False),
])
def test_is_mcp_query_is_precise(q, expected, monkeypatch):
    import app.features.chat.agent as ua

    monkeypatch.setattr(ua, "_is_nse_query_llm", lambda q: False)
    assert ua.is_mcp_query(q) is expected


def test_blank_search_argument_is_filled(monkeypatch):
    import app.features.chat.agent as ua
    from app.features.chat.tools import ToolDef

    t = ToolDef(name="hf__hub_repo_search", category="mcp", description="[x] Search repositories", parameters={},
                function=None)
    t.connector = {"tool": "hub_repo_search", "name": "HF", "slug": "hf",
                   "input_schema": {"type": "object", "properties": {"query": {"type": "string"},
                                                                     "limit": {"type": "integer"}}}}
    monkeypatch.setattr(ua, "chat", lambda *a, **k: '{"tool": "hub_repo_search", "args": {"query": "", "limit": 5}}')
    td, args, problem = ua._choose_connector_call("sentiment analysis models", [t, t])
    assert problem == "" and args == {"query": "sentiment analysis models", "limit": 5}


def test_react_loop_stops_on_repeated_identical_call(monkeypatch):
    import app.features.chat.agent as ua
    from app.features.chat.tools import FileStore

    calls = {"n": 0}

    def fake_stream_chat(messages, **kw):
        calls["n"] += 1
        return 'Thought: look it up\nAction: {"tool": "list_models", "args": {}}'

    # without a stream callback the loop uses chat(); patch both
    monkeypatch.setattr(ua, "stream_chat", fake_stream_chat)
    monkeypatch.setattr(ua, "chat", fake_stream_chat)
    monkeypatch.setattr(ua, "is_general_query", lambda q, s: "tools")
    monkeypatch.setattr(ua, "_synthesize_collected", lambda q, obs, tc: "stopped early")
    monkeypatch.setattr(ua, "_build_result", lambda answer, *a, **k: {"answer": answer})
    out = ua.run_agent("anything", FileStore(), [])
    assert out["answer"] == "stopped early"
    assert calls["n"] == 2  # first call runs the (unknown) tool; the identical repeat ends the loop


def test_nse_question_with_mcp_off_is_plain_chat():
    import app.features.chat.agent as ua
    from app.features.chat.tools import FileStore

    store = FileStore()
    store.mcp_disabled = True
    assert ua.is_general_query("Who is the CEO of NSE?", store) == "general"
    store.mcp_disabled = False
    assert ua.is_general_query("Who is the CEO of NSE?", store) == "tools"
