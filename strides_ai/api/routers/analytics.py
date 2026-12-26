"""Analytics routes: weekly History and conditional Race build."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from ...analytics.coverage import build_coverage
from ...analytics.history import VALID_WEEKS, build_history
from ...analytics.race_build import build_race_build
from ...config import VALID_MODES
from ...db import activities as crud
from ...db import calendar as calendar_crud
from ...db import profiles as profile_crud
from ...db import settings as settings_crud
from ...db.engine import get_session
from ...units import UnitSystem
from ..deps import get_units

router = APIRouter()


def _validate_mode(mode: str) -> str:
    if mode not in VALID_MODES:
        raise HTTPException(status_code=400, detail=f"Unsupported mode: {mode!r}")
    return mode


def _load_coverage_inputs(session: Session, mode: str, units: UnitSystem, today: date):
    all_rows = [r.model_dump() for r in crud.get_all(session)]
    mode_rows = [r.model_dump() for r in crud.get_for_mode(session, mode)]
    last_sync_at = settings_crud.get(session, "last_sync_at")
    covered, coverage = build_coverage(all_rows, mode_rows, last_sync_at, today, units)
    return all_rows, mode_rows, covered, coverage


@router.get("/analytics/race")
def analytics_race(
    mode: str = "hybrid",
    entry_id: Optional[int] = None,
    baseline_id: Optional[int] = None,
    session: Session = Depends(get_session),
    units: UnitSystem = Depends(get_units),
):
    mode = _validate_mode(mode)
    today = date.today()
    all_rows, _mode_rows, covered, coverage = _load_coverage_inputs(session, mode, units, today)
    plan_rows = calendar_crud.get_plan_rows(session)
    race_build = build_race_build(
        all_rows,
        plan_rows,
        mode,
        units,
        today,
        covered,
        entry_id=entry_id,
        baseline_id=baseline_id,
    )
    return {
        "mode": mode,
        "unit_system": units.value,
        "coverage": coverage,
        **race_build.model_dump(),
    }


@router.get("/analytics/history")
def analytics_history(
    mode: str = "hybrid",
    weeks: int = 26,
    session: Session = Depends(get_session),
    units: UnitSystem = Depends(get_units),
):
    mode = _validate_mode(mode)
    if weeks not in VALID_WEEKS:
        raise HTTPException(status_code=400, detail="weeks must be 26 or 52")
    today = date.today()
    _all_rows, mode_rows, covered, coverage = _load_coverage_inputs(session, mode, units, today)
    max_hr = profile_crud.get_max_hr(session)
    history = build_history(
        mode_rows,
        mode,
        units,
        today,
        covered,
        weeks=weeks,
        max_hr_setting=max_hr,
    )
    return {
        "mode": mode,
        "unit_system": units.value,
        "coverage": coverage,
        **history.model_dump(),
    }
