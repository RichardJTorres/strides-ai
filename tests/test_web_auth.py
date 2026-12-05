"""App password login and the browser Strava OAuth flow."""

import json
import time
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from strides_ai import auth
from strides_ai.api import login
from strides_ai.api.app import app
from strides_ai.config import get_settings


@pytest.fixture
def settings(monkeypatch, tmp_path):
    monkeypatch.setattr(login, "SECRET_FILE", tmp_path / "session_secret")
    monkeypatch.setattr(auth, "TOKEN_FILE", tmp_path / "token.json")
    s = get_settings()
    for name, value in {
        "app_password": "",
        "public_url": "",
        "strava_client_id": "123",
        "strava_client_secret": "shh",
    }.items():
        monkeypatch.setattr(s, name, value)
    return s


@pytest.fixture
def client(settings):
    # No `with`: the lifespan (LLM backend start-up) is not needed for these routes.
    return TestClient(app, base_url="http://testserver", follow_redirects=False)


# ── Login ─────────────────────────────────────────────────────────────────────


def test_no_password_means_no_login(client):
    assert client.get("/api/auth/session").json() == {"required": False, "authenticated": True}
    assert client.get("/api/strava/status").status_code == 200


def test_password_blocks_api_and_uploads_until_login(client, settings):
    settings.app_password = "correct horse"
    assert client.get("/api/strava/status").status_code == 401
    assert client.get("/uploads/x.png").status_code == 401
    assert client.get("/api/auth/session").json() == {"required": True, "authenticated": False}

    assert client.post("/api/auth/login", json={"password": "nope"}).status_code == 401
    res = client.post("/api/auth/login", json={"password": "correct horse"})
    assert res.status_code == 200
    cookie = res.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie

    assert client.get("/api/strava/status").status_code == 200
    assert client.get("/api/auth/session").json()["authenticated"] is True

    client.post("/api/auth/logout")
    assert client.get("/api/strava/status").status_code == 401


def test_https_public_url_makes_the_cookie_secure(client, settings):
    settings.app_password = "pw"
    settings.public_url = "https://strides.example.com"
    res = client.post("/api/auth/login", json={"password": "pw"})
    assert "Secure" in res.headers["set-cookie"]


def test_session_is_rejected_when_forged_expired_or_password_changed(settings):
    settings.app_password = "pw"
    good = login.make_session()
    assert login.session_valid(good)
    expires, sig = good.split(".")
    assert not login.session_valid(f"{int(expires) + 1}.{sig}")
    assert not login.session_valid(good, now=time.time() + 31 * 86400)
    assert not login.session_valid("garbage")
    settings.app_password = "new"
    assert not login.session_valid(good)


def test_health_check_stays_public(client, settings, tmp_db):
    settings.app_password = "pw"
    assert client.get("/api/health").status_code == 200


def test_non_api_paths_stay_public(client, settings):
    settings.app_password = "pw"
    # The SPA shell itself carries no data; only /api and /uploads are guarded.
    assert client.get("/").status_code == 404


# ── Strava OAuth ──────────────────────────────────────────────────────────────


def test_connect_redirects_to_strava_with_state_and_callback(client):
    res = client.get("/api/strava/connect")
    assert res.status_code == 303
    url = urlparse(res.headers["location"])
    params = parse_qs(url.query)
    assert url.netloc == "www.strava.com"
    assert params["redirect_uri"] == ["http://testserver/api/strava/callback"]
    assert params["state"][0] == client.cookies.get("strava_oauth_state")


def test_public_url_sets_the_redirect_uri(client, settings):
    settings.public_url = "https://strides.example.com"
    res = client.get("/api/strava/connect")
    params = parse_qs(urlparse(res.headers["location"]).query)
    assert params["redirect_uri"] == ["https://strides.example.com/api/strava/callback"]


def test_callback_exchanges_code_and_stores_token(client, monkeypatch):
    calls = []

    def fake_exchange(client_id, client_secret, code):
        calls.append(code)
        auth._save_token({"access_token": "a", "athlete": {"firstname": "Ann", "lastname": "Lee"}})

    monkeypatch.setattr(auth, "exchange_code", fake_exchange)
    client.get("/api/strava/connect")
    state = client.cookies.get("strava_oauth_state")
    res = client.get(f"/api/strava/callback?code=abc&state={state}&scope=read")
    assert res.status_code == 303
    assert res.headers["location"] == "http://testserver/?strava=connected#settings"
    assert calls == ["abc"]
    status = client.get("/api/strava/status").json()
    assert status["connected"] is True and status["athlete"] == "Ann Lee"


def test_callback_rejects_a_wrong_state(client, monkeypatch):
    monkeypatch.setattr(auth, "exchange_code", lambda *a: pytest.fail("must not exchange"))
    client.get("/api/strava/connect")
    res = client.get("/api/strava/callback?code=abc&state=forged")
    assert res.headers["location"].endswith("?strava=expired#settings")


def test_callback_reports_a_denial(client):
    client.get("/api/strava/connect")
    state = client.cookies.get("strava_oauth_state")
    res = client.get(f"/api/strava/callback?error=access_denied&state={state}")
    assert res.headers["location"].endswith("?strava=denied#settings")


def test_no_token_raises_instead_of_opening_a_browser(settings):
    with pytest.raises(auth.StravaNotConnected):
        auth.get_access_token("123", "shh")


def test_refresh_keeps_the_athlete(settings, monkeypatch):
    auth._save_token(
        {"access_token": "old", "refresh_token": "r", "expires_at": 0, "athlete": {"id": 7}}
    )

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"access_token": "new", "refresh_token": "r2", "expires_at": 9e9}

    monkeypatch.setattr(auth.httpx, "post", lambda *a, **k: Resp())
    assert auth.get_access_token("123", "shh") == "new"
    assert json.loads(auth.TOKEN_FILE.read_text())["athlete"] == {"id": 7}


def test_sync_without_a_token_says_to_connect(client, tmp_db):
    res = client.post("/api/strava/sync")
    assert res.status_code == 503
    assert "Connect it in Settings" in res.json()["detail"]


def test_odd_cookies_are_rejected_not_errors(client, settings):
    settings.app_password = "pw"
    for value in ["²." + "a" * 64, "1.é", "9" * 40 + "." + "a" * 64]:
        raw = f"strides_session={value}".encode("utf-8")
        res = client.get("/api/strava/status", headers=[(b"cookie", raw)])
        assert res.status_code == 401


def test_token_file_is_private(settings):
    auth._save_token({"access_token": "a"})
    assert auth.TOKEN_FILE.stat().st_mode & 0o777 == 0o600
