"""FastAPI application factory."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .. import db
from ..config import UPLOADS_DIR, get_settings
from ..modes import MODES
from .conversations import recover_interrupted_turns
from .deps import init_backend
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Vite dev server
    allow_methods=["*"],
    allow_headers=["*"],
)
# Added after CORS, so it runs first: refuses state-changing requests started by another site.
app.add_middleware(CrossSiteGuard)

app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR), check_dir=False), name="uploads")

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
