"""App password login: a signed session cookie in front of every /api and /uploads route.

Off unless ``APP_PASSWORD`` is set. The cookie holds an expiry and an HMAC of it, keyed by a
random secret kept in the data directory together with the password, so changing the password
signs everyone out. Single-user app: there are no accounts, only "knows the password".
"""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from ..auth import write_private
from ..config import DATA_DIR, get_settings

COOKIE_NAME = "strides_session"
SESSION_DAYS = 30
FAILED_LOGIN_DELAY_S = 1.0
SECRET_FILE = DATA_DIR / "session_secret"

# Reachable without a session: the login itself, what the UI asks before showing it, and the
# container health check (it reports only that the process and database answer).
PUBLIC_PATHS = frozenset(
    {"/api/auth/session", "/api/auth/login", "/api/auth/logout", "/api/health"}
)
PROTECTED_PREFIXES = ("/api/", "/uploads/")

router = APIRouter()
# Failed logins wait their delay one at a time, so parallel guessing gains nothing.
_failed_login_lock = asyncio.Lock()


def login_required() -> bool:
    return bool(get_settings().app_password)


def _secret() -> bytes:
    if not SECRET_FILE.exists():
        write_private(SECRET_FILE, secrets.token_hex(32))
    return SECRET_FILE.read_text().strip().encode()


def _key() -> bytes:
    return hmac.new(_secret(), get_settings().app_password.encode(), hashlib.sha256).digest()


def _sign(expires: int) -> str:
    return hmac.new(_key(), str(expires).encode(), hashlib.sha256).hexdigest()


def make_session(now: float | None = None) -> str:
    expires = int((now or time.time()) + SESSION_DAYS * 86400)
    return f"{expires}.{_sign(expires)}"


def session_valid(value: str | None, now: float | None = None) -> bool:
    match = re.fullmatch(r"([0-9]{1,12})\.([0-9a-f]{64})", value or "")
    if not match or int(match[1]) < (now or time.time()):
        return False
    return hmac.compare_digest(match[2], _sign(int(match[1])))


def secure_cookie(request: Request) -> bool:
    public_url = get_settings().public_url
    if public_url:
        return public_url.startswith("https://")
    return request.url.scheme == "https"


def _cookie_from_scope(scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == b"cookie":
            for part in value.decode("latin-1").split(";"):
                key, _, val = part.strip().partition("=")
                if key == COOKIE_NAME:
                    return val
    return None


class LoginMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so chat's SSE stream passes through untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or not login_required():
            return await self.app(scope, receive, send)
        path = scope["path"]
        if (
            path.startswith(PROTECTED_PREFIXES)
            and path not in PUBLIC_PATHS
            and not session_valid(_cookie_from_scope(scope))
        ):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            body = json.dumps({"detail": "Not signed in"}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        return await self.app(scope, receive, send)


class LoginBody(BaseModel):
    password: str


@router.get("/auth/session")
def session_state(request: Request):
    required = login_required()
    return {
        "required": required,
        "authenticated": not required or session_valid(request.cookies.get(COOKIE_NAME)),
    }


@router.post("/auth/login")
async def login(body: LoginBody, request: Request, response: Response):
    if not login_required():
        return {"authenticated": True}
    expected = get_settings().app_password.encode()
    if not hmac.compare_digest(body.password.encode(), expected):
        async with _failed_login_lock:  # slows guessing; the password's length does the rest
            await asyncio.sleep(FAILED_LOGIN_DELAY_S)
        raise HTTPException(status_code=401, detail="Wrong password")
    response.set_cookie(
        COOKIE_NAME,
        make_session(),
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=secure_cookie(request),
        path="/",
    )
    return {"authenticated": True}


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"authenticated": False}
