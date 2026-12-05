"""Connect Strava through the browser: /strava/connect -> Strava -> /strava/callback."""

import logging
import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from ... import auth
from ...config import get_settings
from ..login import secure_cookie

router = APIRouter()
log = logging.getLogger(__name__)

STATE_COOKIE = "strava_oauth_state"
STATE_MAX_AGE_S = 600


def _base_url(request: Request) -> str:
    """PUBLIC_URL when set; else the URL the browser used (the Vite proxy keeps its Host)."""
    return get_settings().public_url or str(request.base_url).rstrip("/")


def redirect_uri(request: Request) -> str:
    return _base_url(request) + auth.CALLBACK_PATH


def _back_to_settings(request: Request, result: str) -> RedirectResponse:
    response = RedirectResponse(f"{_base_url(request)}/?strava={result}#settings", status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/api/strava")
    return response


@router.get("/strava/status")
def strava_status(request: Request):
    settings = get_settings()
    return {
        "configured": bool(settings.strava_client_id and settings.strava_client_secret),
        **auth.connection_status(),
        "redirect_uri": redirect_uri(request),
    }


@router.get("/strava/connect")
def strava_connect(request: Request):
    settings = get_settings()
    if not settings.strava_client_id or not settings.strava_client_secret:
        raise HTTPException(status_code=503, detail="Strava is not configured")
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(
        auth.authorization_url(settings.strava_client_id, redirect_uri(request), state),
        status_code=303,
    )
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_MAX_AGE_S,
        httponly=True,
        samesite="lax",  # sent on Strava's top-level redirect back to us
        secure=secure_cookie(request),
        path="/api/strava",
    )
    return response


@router.get("/strava/callback")
def strava_callback(
    request: Request, code: str | None = None, state: str | None = None, error: str | None = None
):
    expected = request.cookies.get(STATE_COOKIE)
    if not expected or not state or not secrets.compare_digest(expected, state):
        return _back_to_settings(request, "expired")
    if error or not code:
        return _back_to_settings(request, "denied")
    settings = get_settings()
    try:
        auth.exchange_code(settings.strava_client_id, settings.strava_client_secret, code)
    except Exception:
        log.exception("Strava code exchange failed")
        return _back_to_settings(request, "failed")
    return _back_to_settings(request, "connected")
