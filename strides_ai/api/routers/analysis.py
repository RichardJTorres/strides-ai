"""Deep-dive analysis endpoint."""

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlmodel import Session

from ...activity_context import planned_workout_block
from ...analysis import RateLimitError
from ...compliance import compliance_for_range
from ...db import activities as crud
from ...db import readiness as readiness_crud
from ...db import get_all_activities, get_all_memories, get_profile_fields, get_training_plan
from ...memory_context import memories_section
from ...db.engine import get_session
from ...profile import profile_to_text
from ...readiness import (
    BASELINE_DAYS,
    compute_baselines,
    render_day_readiness,
)
from ...sources import get_source_for_activity
from ...sources.base import AuthError, ConfigurationError, NoDataError
from ...units import UnitSystem
from ..deps import get_backend, get_units

router = APIRouter()
log = logging.getLogger(__name__)


class DeepDiveResponse(BaseModel):
    activity_id: int
    report: str
    cached: bool
    completed_at: str | None
    model: str | None = None


class NotesRequest(BaseModel):
    notes: str | None = None
    perceived_exertion: float | None = Field(default=None, ge=1, le=10, allow_inf_nan=False)


@router.patch("/activities/{activity_id}/notes", status_code=204)
async def save_notes(
    activity_id: int,
    body: NotesRequest,
    session: Session = Depends(get_session),
) -> None:
    """Persist user-authored notes and/or RPE (1–10) for an activity."""
    if crud.get(session, activity_id) is None:
        raise HTTPException(status_code=404, detail="Activity not found")
    updates: dict = {}
    if "notes" in body.model_fields_set:
        updates["user_notes"] = body.notes
    if "perceived_exertion" in body.model_fields_set:
        updates["perceived_exertion"] = body.perceived_exertion
    if updates:
        crud.update_analysis(session, activity_id, updates)


def _readiness_context(session: Session, activity) -> str:
    """Subjective readiness logged on the activity's date, with 28-day baselines."""
    try:
        when = date.fromisoformat((activity.date or "")[:10])
    except ValueError:
        return ""
    row = readiness_crud.get(session, when.isoformat())
    if row is None:
        return ""
    start = (when - timedelta(days=BASELINE_DAYS - 1)).isoformat()
    history = [r.model_dump() for r in readiness_crud.list_range(session, start, when.isoformat())]
    baselines = compute_baselines(history, when)
    line = render_day_readiness(row.model_dump(), baselines)
    return f"## Readiness on this day\n{line}" if line else ""


def _planned_context(activity, units: UnitSystem) -> str:
    """The planned workout for the activity's day, so the deep dive can judge it against intent."""
    try:
        when = date.fromisoformat(activity.date or "")
    except ValueError:
        return ""
    plan_rows = get_training_plan(activity.date, activity.date)
    if not plan_rows:
        return ""
    scored = compliance_for_range(plan_rows, get_all_activities(), when, when, date.today(), units)
    # A date can hold several entries: use the one this activity was matched to, else the first.
    day = next((d for d in scored if d.matched_activity_id == activity.id), None)
    is_match = day is not None
    if day is None:
        day = scored[0] if scored else None
    row = next((r for r in plan_rows if day is not None and r.get("id") == day.entry_id), None)
    return planned_workout_block(row or plan_rows[0], day, units, is_match=is_match)


@router.post("/activities/{activity_id}/deep-dive", response_model=DeepDiveResponse)
async def deep_dive(
    activity_id: int,
    request: Request,
    force: bool = False,
    session: Session = Depends(get_session),
    backend=Depends(get_backend),
    units: UnitSystem = Depends(get_units),
) -> DeepDiveResponse:
    """
    Generate (or return cached) a deep-dive LLM analysis for a single activity.

    Set force=true to regenerate even if a cached report exists.
    """
    activity = crud.get(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="Activity not found")

    if activity.deep_dive_report and not force:
        return DeepDiveResponse(
            activity_id=activity_id,
            report=activity.deep_dive_report,
            cached=True,
            completed_at=activity.deep_dive_completed_at,
            model=activity.deep_dive_model,
        )

    mode = getattr(request.app.state, "mode", "running")
    source = get_source_for_activity(activity)

    try:
        system_prompt, user_content = await run_in_threadpool(
            source.build_deep_dive_content, activity, backend, units
        )
    except ConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    except AuthError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except RateLimitError:
        raise HTTPException(status_code=429, detail="Rate limit reached — try again shortly")
    except NoDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        log.error("deep dive source error for activity %s: %s", activity_id, exc)
        raise HTTPException(status_code=502, detail="Failed to fetch activity data")

    # Enrich system prompt with athlete profile and coaching memories
    profile_text = profile_to_text(get_profile_fields(mode), mode, units)
    if profile_text:
        system_prompt += f"\n\n{profile_text}"

    context = memories_section(get_all_memories())
    if context:
        system_prompt += f"\n\n{context}"

    planned = _planned_context(activity, units)
    if planned:
        system_prompt += f"\n\n{planned}"

    readiness_block = _readiness_context(session, activity)
    if readiness_block:
        system_prompt += f"\n\n{readiness_block}"

    def _run_llm():
        return backend.stateless_turn(
            system_prompt, user_content, on_token=lambda _: None, source="deep_dive"
        )

    try:
        report = await asyncio.get_event_loop().run_in_executor(None, _run_llm)
    except Exception as exc:
        log.error("LLM deep dive failed for activity %s: %s", activity_id, exc)
        raise HTTPException(status_code=500, detail="LLM analysis failed")

    completed_at = datetime.now(timezone.utc).isoformat()
    model_label = backend.label
    crud.update_analysis(
        session,
        activity_id,
        {
            "deep_dive_report": report,
            "deep_dive_completed_at": completed_at,
            "deep_dive_model": model_label,
        },
    )
    return DeepDiveResponse(
        activity_id=activity_id,
        report=report,
        cached=False,
        completed_at=completed_at,
        model=model_label,
    )
