"""Daily subjective readiness check-in routes."""

from datetime import date as date_cls, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlmodel import Session

from ...db import readiness as crud
from ...db.engine import get_session
from ...readiness import (
    BASELINE_DAYS,
    HRV_MAX,
    HRV_MIN,
    NOTES_MAX_CHARS,
    RATING_MAX,
    RATING_MIN,
    RHR_MAX,
    RHR_MIN,
    compute_baselines,
    compute_readiness_alerts,
)

router = APIRouter()


def _parse_iso_date(raw: str, name: str = "date") -> date_cls:
    try:
        parsed = date_cls.fromisoformat(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} must be YYYY-MM-DD")
    if parsed.isoformat() != raw:
        raise HTTPException(status_code=400, detail=f"{name} must be YYYY-MM-DD")
    return parsed


class ReadinessBody(BaseModel):
    sleep_quality: int | None = Field(default=None, ge=RATING_MIN, le=RATING_MAX)
    soreness: int | None = Field(default=None, ge=RATING_MIN, le=RATING_MAX)
    resting_hr: int | None = Field(default=None, ge=RHR_MIN, le=RHR_MAX)
    hrv_ms: float | None = Field(default=None, ge=HRV_MIN, le=HRV_MAX)
    niggle: bool = False
    illness: bool = False
    notes: str | None = Field(default=None, max_length=NOTES_MAX_CHARS)

    @field_validator("notes")
    @classmethod
    def _clean_notes(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _require_any_signal(self) -> "ReadinessBody":
        if (
            self.sleep_quality is None
            and self.soreness is None
            and self.resting_hr is None
            and self.hrv_ms is None
            and not self.niggle
            and not self.illness
            and not self.notes
        ):
            raise ValueError("Provide at least one rating, flag, biometric, or note")
        return self


def _baselines_for(session: Session, as_of: date_cls) -> tuple[list[dict], dict]:
    start = (as_of - timedelta(days=BASELINE_DAYS - 1)).isoformat()
    rows = [r.model_dump() for r in crud.list_range(session, start, as_of.isoformat())]
    return rows, compute_baselines(rows, as_of)


@router.get("/readiness")
def list_readiness(
    start_date: str | None = None,
    end_date: str | None = None,
    days: int = Query(default=14, ge=1, le=365),
    session: Session = Depends(get_session),
) -> dict:
    """List daily readiness entries plus 28-day baselines and recent alerts."""
    today = date_cls.today()
    end = _parse_iso_date(end_date, "end_date") if end_date else today
    start = (
        _parse_iso_date(start_date, "start_date")
        if start_date
        else (end - timedelta(days=days - 1))
    )
    if start > end:
        raise HTTPException(status_code=400, detail="start_date must be on or before end_date")

    entries = [r.model_dump() for r in crud.list_range(session, start.isoformat(), end.isoformat())]
    baseline_rows, baselines = _baselines_for(session, today)
    alerts = compute_readiness_alerts(baseline_rows, today, baselines=baselines)
    return {"entries": entries, "baselines": baselines, "alerts": alerts}


@router.get("/readiness/{day}")
def get_readiness_day(day: str, session: Session = Depends(get_session)) -> dict:
    """Return one day's readiness check-in (or null) alongside 28-day baselines."""
    parsed = _parse_iso_date(day)
    row = crud.get(session, parsed.isoformat())
    _, baselines = _baselines_for(session, parsed)
    return {"entry": row.model_dump() if row else None, "baselines": baselines}


@router.put("/readiness/{day}")
def put_readiness_day(
    day: str,
    body: ReadinessBody,
    session: Session = Depends(get_session),
) -> dict:
    """Create or replace a day's subjective readiness check-in."""
    parsed = _parse_iso_date(day)
    row = crud.upsert(session, parsed.isoformat(), body.model_dump())
    baseline_rows, baselines = _baselines_for(session, parsed)
    today = date_cls.today()
    alert_as_of = max(today, parsed)
    alert_rows, alert_base = (
        (baseline_rows, baselines)
        if alert_as_of == parsed
        else _baselines_for(session, alert_as_of)
    )
    alerts = compute_readiness_alerts(alert_rows, today, baselines=alert_base)
    return {"entry": row.model_dump(), "baselines": baselines, "alerts": alerts}


@router.delete("/readiness/{day}", status_code=204)
def delete_readiness_day(day: str, session: Session = Depends(get_session)) -> None:
    """Remove a day's readiness check-in."""
    parsed = _parse_iso_date(day)
    if not crud.delete(session, parsed.isoformat()):
        raise HTTPException(status_code=404, detail="No readiness check-in for that date")
