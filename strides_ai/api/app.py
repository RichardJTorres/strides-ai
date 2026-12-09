"""FastAPI application factory."""

from contextlib import asynccontextmanager

import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import db
from ..config import UPLOADS_DIR, WEB_DIST_DIR, get_settings
from ..modes import MODES
from .conversations import recover_interrupted_turns
from .deps import init_backend
from .login import LoginMiddleware, router as login_router
from .security import CrossSiteGuard
from .routers import (
    activities,
    analysis,
    calendar,
    charts,
    chat,
    history,
    memories,
    profile,
    progress,
    settings,
    status,
    strava_auth,
    sync,
    usage,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    saved_mode = db.get_setting("mode", "running")
    saved_provider = db.get_setting("provider", get_settings().provider)
    init_backend(app, mode=saved_mode, provider=saved_provider)
    recover_interrupted_turns()
    yield


# The interactive API docs list every endpoint; off unless API_DOCS=true (handy in development).
_docs = get_settings().api_docs
app = FastAPI(
    title="Strides AI",
    lifespan=lifespan,
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)

# Only for a frontend on another origin (the Vite dev server by default). The built frontend is
# served below from this same origin, so production sets CORS_ORIGINS="" and adds no middleware.
_cors_origins = get_settings().cors_origin_list
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
# Compresses JSON and the frontend bundle (several times smaller over a slow link). Starlette
# never compresses text/event-stream, so chat streaming is unaffected.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
# Nothing under /api or /uploads is reached without a session.
app.add_middleware(LoginMiddleware)
# Added last, so it runs first: refuses state-changing requests started by another site, and
# marks every response nosniff (the login's 401 too).
app.add_middleware(CrossSiteGuard)

app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR), check_dir=False), name="uploads")

app.include_router(login_router, prefix="/api")
app.include_router(strava_auth.router, prefix="/api")
app.include_router(settings.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(activities.router, prefix="/api")
app.include_router(charts.router, prefix="/api")
app.include_router(memories.router, prefix="/api")
app.include_router(profile.router, prefix="/api")
app.include_router(sync.router, prefix="/api")
app.include_router(history.router, prefix="/api")
app.include_router(analysis.router, prefix="/api")
app.include_router(calendar.router, prefix="/api")
app.include_router(progress.router, prefix="/api")
app.include_router(status.router, prefix="/api")
app.include_router(usage.router, prefix="/api")


@app.get("/api/modes")
def get_modes():
    """Return metadata for all coaching modes (used by frontend for tab visibility etc.)."""
    return {
        name: {
            "activity_label": cfg.activity_label,
            "hidden_tabs": sorted(cfg.hidden_tabs),
            "has_analysis": cfg.has_analysis,
        }
        for name, cfg in MODES.items()
    }


@app.api_route("/api/health", methods=["GET", "HEAD"])
def health():
    """Liveness and readiness for container health checks: the process answers and the database
    can be queried. Cheap and unauthenticated; it touches no backend or provider."""
    try:
        with db.get_engine().connect() as conn:
            conn.execute(sa.text("SELECT 1"))
    except Exception as exc:  # any database failure means not ready
        return JSONResponse(
            status_code=503, content={"status": "error", "detail": type(exc).__name__}
        )
    return {"status": "ok"}


# Mounted last so every /api and /uploads route wins. Navigation is hash-based, so no SPA fallback
# is needed: html=True serves index.html for "/".
if WEB_DIST_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIST_DIR), html=True), name="web")
