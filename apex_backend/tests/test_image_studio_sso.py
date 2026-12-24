"""Image Studio sign-in: inert with the flag off, valid one-time links with it on."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.features.image_studio_sso import config as sso_config
from app.features.image_studio_sso.handoff_token import TOKEN_SALT, make_token

SRC = Path(__file__).resolve().parents[1]  # apex_backend/ (holds the app package)
SECRET = "s" * 40
STUDIO = "https://studio.example"


@pytest.fixture
def env(monkeypatch):
    """Settings come only from this dict, never from the developer's llm.env."""
    values: dict[str, str] = {}
    monkeypatch.setattr(sso_config, "_read", lambda key: values.get(key, ""))
    monkeypatch.setattr(sso_config, "_mounted", False)
    return values


@pytest.fixture(autouse=True)
def jwt_check(monkeypatch):
    """Only the bearer token "good" counts as a valid APEX JWT."""
    from app.core.auth import jwt_auth

    monkeypatch.setattr(jwt_auth, "validate_bearer_token", lambda token, secret_key=None: token == "good")


GOOD = {"Authorization": "Bearer good"}


def _on(env, **extra):
    env.update(
        IMAGE_GEN_SSO_ENABLED="true",
        IMAGE_GEN_SSO_SECRET=SECRET,
        IMAGE_GEN_REDIRECT_URL=f"{STUDIO}/create",
        **extra,
    )


def _launch_client() -> TestClient:
    from app.features.image_studio_sso.router import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _studio_reads(url: str, secret: str = SECRET) -> dict:
    """What the Studio's read_token does with the token in ``url``."""
    token = parse_qs(urlparse(url).query)["t"][0]
    return URLSafeTimedSerializer(secret, salt=TOKEN_SALT).loads(token, max_age=60)


# --- off by default -------------------------------------------------------------------


def test_default_is_off(env):
    s = sso_config.get_image_studio_sso_settings()
    assert s.enabled is False and s.configured is False
    assert sso_config.sso_ready() is False


def test_off_ignores_other_values(env):
    env.update(IMAGE_GEN_SSO_SECRET=SECRET, IMAGE_GEN_REDIRECT_URL=STUDIO)
    assert sso_config.get_image_studio_sso_settings().configured is False


@pytest.mark.parametrize("flag", ["", "0", "false", "off", "no", "maybe"])
def test_flag_values_that_mean_off(env, flag):
    _on(env)
    env["IMAGE_GEN_SSO_ENABLED"] = flag
    assert sso_config.get_image_studio_sso_settings().enabled is False


def _served(fastapi_app: FastAPI, path: str) -> bool:
    """True when ``path`` reaches the launch handler (FastAPI's own 404 has no "success" key)."""
    body = TestClient(fastapi_app).post(path).json()
    return "success" in body


LAUNCH_PATHS = ("/image-generation/launch", "/apex-backend/image-generation/launch")


def test_launch_route_not_mounted_when_off(env):
    from app.features.image_studio_sso import mount

    app = FastAPI()
    assert mount(app) is False
    assert not any(_served(app, p) for p in LAUNCH_PATHS)
    assert sso_config._mounted is False


def test_launch_route_mounted_when_on(env):
    from app.features.image_studio_sso import mount

    _on(env)
    app = FastAPI()
    assert mount(app) is True
    assert all(_served(app, p) for p in LAUNCH_PATHS)
    assert sso_config.sso_ready() is True


def test_router_list_uses_the_guarded_mount():
    text = (SRC / "app" / "api" / "router.py").read_text(encoding="utf-8")
    assert "from app.features.image_studio_sso import mount as mount_image_studio_sso" in text
    assert "image_studio_sso.router" not in text  # only mount() decides


def test_light_import_does_not_load_itsdangerous():
    code = (
        "import sys; import app.features.image_studio_sso; "
        "print([m for m in ('itsdangerous','app.features.image_studio_sso.handoff_token') "
        "if m in sys.modules])"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=SRC, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


# --- settings ---------------------------------------------------------------------------


def test_configured_and_read_at_call_time(env):
    _on(env)
    s = sso_config.get_image_studio_sso_settings()
    assert s.configured is True
    assert s.handoff_url == f"{STUDIO}/api/auth/apex-handoff"
    env["IMAGE_GEN_SSO_ENABLED"] = "false"
    assert sso_config.get_image_studio_sso_settings().configured is False


def test_short_secret_counts_as_missing(env):
    _on(env)
    env["IMAGE_GEN_SSO_SECRET"] = "x" * 31
    assert sso_config.get_image_studio_sso_settings().configured is False


def test_no_studio_address_means_not_configured(env):
    _on(env)
    del env["IMAGE_GEN_REDIRECT_URL"]
    assert sso_config.get_image_studio_sso_settings().configured is False


@pytest.mark.parametrize(
    ("redirect", "expected"),
    [
        ("http://localhost:3001/create", "http://localhost:3001/api/auth/apex-handoff"),
        ("studio.nse.internal", "https://studio.nse.internal/api/auth/apex-handoff"),
        ("https://studio.example:8443/a/b?x=1", "https://studio.example:8443/api/auth/apex-handoff"),
        ("ftp://studio.example", None),
    ],
)
def test_handoff_address_from_redirect_url(env, redirect, expected):
    _on(env)
    env["IMAGE_GEN_REDIRECT_URL"] = redirect
    assert sso_config.get_image_studio_sso_settings().handoff_url == expected


def test_explicit_handoff_address_wins(env):
    _on(env, IMAGE_GEN_SSO_URL="https://other.example/studio/api/auth/apex-handoff")
    assert sso_config.get_image_studio_sso_settings().handoff_url == (
        "https://other.example/studio/api/auth/apex-handoff"
    )


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "/relative/path", "https://"])
def test_bad_explicit_address_is_refused(env, bad):
    _on(env, IMAGE_GEN_SSO_URL=bad)
    assert sso_config.get_image_studio_sso_settings().configured is False


def test_repr_hides_secret(env):
    _on(env)
    assert SECRET not in repr(sso_config.get_image_studio_sso_settings())


# --- tokens -----------------------------------------------------------------------------


def test_token_matches_studio_format():
    data = URLSafeTimedSerializer(SECRET, salt=TOKEN_SALT).loads(make_token(SECRET), max_age=60)
    assert set(data) == {"v", "n"} and data["v"] == 1
    assert isinstance(data["n"], str) and 16 <= len(data["n"]) <= 64


def test_token_needs_the_same_secret():
    with pytest.raises(BadSignature):
        URLSafeTimedSerializer("t" * 40, salt=TOKEN_SALT).loads(make_token(SECRET))


def test_each_token_has_a_new_nonce():
    s = URLSafeTimedSerializer(SECRET, salt=TOKEN_SALT)
    nonces = {s.loads(make_token(SECRET))["n"] for _ in range(20)}
    assert len(nonces) == 20


# --- the route --------------------------------------------------------------------------


def test_launch_404_when_not_configured(env):
    r = _launch_client().post("/image-generation/launch")
    assert r.status_code == 404
    assert r.json()["success"] is False
    assert r.headers["cache-control"] == "no-store"


def test_launch_returns_studio_link(env):
    _on(env)
    r = _launch_client().post("/image-generation/launch", headers=GOOD)
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    url = r.json()["url"]
    assert url.startswith(f"{STUDIO}/api/auth/apex-handoff?t=")
    assert _studio_reads(url)["v"] == 1


def test_launch_keeps_existing_query(env):
    _on(env, IMAGE_GEN_SSO_URL=f"{STUDIO}/api/auth/apex-handoff?x=1")
    url = _launch_client().post("/image-generation/launch", headers=GOOD).json()["url"]
    assert "?x=1&t=" in url
    assert _studio_reads(url)["v"] == 1


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer bad"}, {"Authorization": "good"}, {"Authorization": "Basic good"},
     {"Authorization": "Bearer "}],
)
def test_launch_needs_a_valid_jwt(env, headers):
    _on(env)
    r = _launch_client().post("/image-generation/launch", headers=headers)
    assert r.status_code == 401
    assert "url" not in r.json()
    assert r.headers["cache-control"] == "no-store"


def test_launch_401_when_jwt_check_errors(env, monkeypatch):
    from app.core.auth import jwt_auth

    def boom(token, secret_key=None):
        raise RuntimeError("no secret")

    monkeypatch.setattr(jwt_auth, "validate_bearer_token", boom)
    _on(env)
    assert _launch_client().post("/image-generation/launch", headers=GOOD).status_code == 401


def test_launch_only_accepts_post(env):
    _on(env)
    assert _launch_client().get("/image-generation/launch").status_code == 405


def test_status_reports_sso(env):
    from app.features.image_generation.api import router

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    assert c.get("/image-generation/status").json()["sso"] is False
    _on(env)
    assert c.get("/image-generation/status").json()["sso"] is False  # route not mounted yet
    sso_config.mark_mounted()
    assert c.get("/image-generation/status").json()["sso"] is True
