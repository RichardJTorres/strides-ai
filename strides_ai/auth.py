"""Strava OAuth2: authorization URL, code exchange, token storage and auto-refresh.

The browser leg runs through the web app (`api/routers/strava_auth.py`): the athlete opens
``/api/strava/connect``, Strava redirects back to ``/api/strava/callback`` and the code is
exchanged here. Nothing in this module opens a browser or listens on a port, so the server can
run anywhere.
"""

import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from strides_ai.config import DATA_DIR

TOKEN_FILE = DATA_DIR / "token.json"
AUTH_URL = "https://www.strava.com/oauth/authorize"
TOKEN_URL = "https://www.strava.com/oauth/token"
SCOPES = "read,activity:read_all"
CALLBACK_PATH = "/api/strava/callback"


class StravaNotConnected(RuntimeError):
    """No Strava token is stored yet: the athlete has to connect Strava in Settings."""

    def __init__(self):
        super().__init__("Strava is not connected. Connect it in Settings.")


def write_private(path: Path, text: str) -> None:
    """Write a file only its owner can read, with no moment where it is world-readable."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    path.chmod(0o600)  # an existing file keeps its old mode through os.open


def _load_token() -> dict | None:
    if TOKEN_FILE.exists():
        return json.loads(TOKEN_FILE.read_text())
    return None


def _save_token(token: dict) -> None:
    write_private(TOKEN_FILE, json.dumps(token, indent=2))


def _is_expired(token: dict) -> bool:
    # Refresh 60 seconds before actual expiry
    return token.get("expires_at", 0) < time.time() + 60


def _refresh_token(client_id: str, client_secret: str, token: dict) -> dict:
    resp = httpx.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": token["refresh_token"],
        },
    )
    resp.raise_for_status()
    # A refresh response has no athlete; keep the one the authorization stored.
    new_token = {**token, **resp.json()}
    _save_token(new_token)
    return new_token


def authorization_url(client_id: str, redirect_uri: str, state: str) -> str:
    """Strava's consent page; it sends the athlete back to ``redirect_uri`` with a code."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "approval_prompt": "auto",
        "scope": SCOPES,
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def exchange_code(client_id: str, client_secret: str, code: str) -> dict:
    """Trade the callback's code for a token and store it."""
    resp = httpx.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
        },
    )
    resp.raise_for_status()
    token = resp.json()
    _save_token(token)
    return token


def connection_status() -> dict:
    """Whether a token is stored, and the athlete it belongs to when Strava sent one."""
    token = _load_token()
    if not token:
        return {"connected": False, "athlete": None}
    athlete = token.get("athlete") or {}
    name = " ".join(p for p in (athlete.get("firstname"), athlete.get("lastname")) if p)
    return {"connected": True, "athlete": name or None}


def get_access_token(client_id: str, client_secret: str) -> str:
    """
    Return a valid Strava access token.

    - If a stored token exists and is still valid, return it immediately.
    - If stored but expired, auto-refresh and return the new token.
    - If no token is stored, raise ``StravaNotConnected``: connecting is a browser flow that
      starts from Settings, never from a sync.
    """
    token = _load_token()
    if not token:
        raise StravaNotConnected()
    if _is_expired(token):
        token = _refresh_token(client_id, client_secret, token)
    return token["access_token"]
