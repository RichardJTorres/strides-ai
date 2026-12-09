"""Activities routes: list activities and serve downsampled cached streams."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from ...activity_types import LIFT_TYPES, RUN_TYPES
from ...analysis import RateLimitError, render_analysis_summary
from ...config import VALID_MODES
from ...db import activities as crud
from ...db import streams as streams_crud
from ...db.engine import get_session
from ...decoupling import gate_decoupling, gate_efficiency
from ...sources import strava_source
from ...sources.base import AuthError, ConfigurationError
from ...streams import downsample_streams
from ...units import UnitSystem
from ..deps import get_units

router = APIRouter()


@router.get("/activities")
def get_activities(
    mode: str | None = None,
    session: Session = Depends(get_session),
    units: UnitSystem = Depends(get_units),
):
    if mode and mode in VALID_MODES:
        rows = crud.get_for_mode(session, mode)
    else:
        rows = crud.get_all(session)
    # Measurements stay SI (the UI converts); only the prose summary is rendered server-side.
    # The raw source payload (route polyline and all) is never read by the UI and was most of
    # the response: megabytes on every page that lists activities.
    result = []
    for r in rows:
        row = gate_efficiency(gate_decoupling(r.model_dump(exclude={"raw_json"})))
        row["analysis_summary"] = render_analysis_summary(row, units)
        result.append(row)
    return result


@router.get("/activities/{activity_id}/streams")
def get_activity_streams(
    activity_id: int,
    fetch: bool = False,
    max_points: int = Query(300, ge=30, le=1000),
    session: Session = Depends(get_session),
):
    """Return downsampled SI time-series streams for an activity chart.

    Reads the local ``activity_streams`` cache by default (zero Strava API calls).
    Pass ``fetch=true`` to fetch and cache streams on demand for older uncached activities.
    """
    activity = crud.get(session, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="Activity not found")

    is_run = activity.sport_type in RUN_TYPES
    streams = streams_crud.get(session, activity_id)
    cached = streams is not None
    no_streams = False

    if streams is None and fetch:
        if activity.source == "hevy" or activity.sport_type in LIFT_TYPES:
            no_streams = True
        else:
            try:
                fetched = strava_source.fetch_and_cache_streams(activity_id)
            except RateLimitError:
                raise HTTPException(
                    status_code=429, detail="Strava rate limit reached — try again shortly"
                )
            except (ConfigurationError, AuthError) as exc:
                raise HTTPException(status_code=503, detail=str(exc))
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Failed to fetch streams: {exc}")
            if fetched:
                streams = fetched
                cached = True
            else:
                no_streams = True
                if activity.analysis_status != "skipped":
                    crud.update_analysis(session, activity_id, {"analysis_status": "skipped"})

    if not streams:
        return {
            "activity_id": activity_id,
            "available": False,
            "cached": False,
            "no_streams": no_streams,
            "is_run": is_run,
            "sample_count": 0,
            "channels": [],
            "points": [],
        }

    shaped = downsample_streams(streams, is_run=is_run, max_points=max_points)
    has_chart_data = bool(shaped["points"] and shaped["channels"])
    return {
        "activity_id": activity_id,
        "available": has_chart_data,
        "cached": cached and has_chart_data,
        "no_streams": no_streams or not has_chart_data,
        "is_run": is_run,
        **shaped,
    }
