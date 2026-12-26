"""Data coverage and excluded-recording summary for Analytics.

Pure and deterministic: takes `today` and `last_sync_at` explicitly so coverage never
depends on wall-clock state. `covered_through` is the later of the last sync's local date
and the latest activity date, capped at `today` (or None when there are neither activities
nor a sync timestamp).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from pydantic import BaseModel

from ..dates import parse_day
from ..recording_quality import DURATION_NA_LABELS, duration_validity
from ..units import Quantity, UnitSystem, format_value


class ExcludedRecording(BaseModel):
    activity_id: int
    date: str
    name: str
    sport_type: str
    raw_moving_time_s: int
    duration_formatted: str
    distance_m: float
    distance_formatted: str
    reason_code: str
    reason: str


class CoveragePayload(BaseModel):
    covered_through: Optional[str] = None
    covered_through_label: Optional[str] = None
    today: str
    is_stale: bool
    last_sync_at: Optional[str] = None
    excluded_recordings: list[ExcludedRecording] = []
    excluded_hours: float = 0.0


def _sync_local_date(last_sync_at: str | None) -> date | None:
    if not last_sync_at or not isinstance(last_sync_at, str):
        return None
    raw = last_sync_at.strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return parse_day(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().date()


def compute_covered_through(
    all_activity_rows: list[dict],
    last_sync_at: str | None,
    today: date,
) -> date | None:
    """Later of last sync's local date and latest activity date, capped at `today`."""
    candidates: list[date] = []
    sync_day = _sync_local_date(last_sync_at)
    if sync_day is not None:
        candidates.append(sync_day)
    latest_act: date | None = None
    for row in all_activity_rows:
        d = parse_day(row.get("date"))
        if d is not None and (latest_act is None or d > latest_act):
            latest_act = d
    if latest_act is not None:
        candidates.append(latest_act)
    if not candidates:
        return None
    return min(max(candidates), today)


def format_short_day(day: date) -> str:
    """Format a date as e.g. 'Sat Dec 12' (no leading zero on day)."""
    return f"{day:%a %b} {day.day}"


def _format_hours_minutes(seconds: int) -> str:
    if seconds <= 0:
        return "—"
    hours, rem = divmod(int(seconds), 3600)
    mins = round(rem / 60)
    if mins == 60:
        hours += 1
        mins = 0
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


def build_coverage(
    all_activity_rows: list[dict],
    mode_activity_rows: list[dict],
    last_sync_at: str | None,
    today: date,
    units: UnitSystem,
) -> tuple[date | None, CoveragePayload]:
    """Compute `covered_through` (from all activities + sync) and excluded recordings (for mode)."""
    units = UnitSystem.parse(units)
    covered = compute_covered_through(all_activity_rows, last_sync_at, today)

    excluded: list[ExcludedRecording] = []
    raw_seconds_total = 0
    for row in mode_activity_rows:
        ok, reason = duration_validity(row)
        if ok or reason is None:
            continue
        moving_s = int(round(float(row.get("moving_time_s") or 0)))
        dist_m = float(row.get("distance_m") or 0.0)
        day = parse_day(row.get("date"))
        raw_seconds_total += moving_s
        excluded.append(
            ExcludedRecording(
                activity_id=int(row.get("id") or 0),
                date=day.isoformat() if day else str(row.get("date") or ""),
                name=str(row.get("name") or "Activity"),
                sport_type=str(row.get("sport_type") or ""),
                raw_moving_time_s=moving_s,
                duration_formatted=_format_hours_minutes(moving_s),
                distance_m=round(dist_m, 1),
                distance_formatted=format_value(dist_m, Quantity.DISTANCE, units, decimals=1),
                reason_code=reason,
                reason=DURATION_NA_LABELS.get(reason, reason),
            )
        )
    excluded.sort(key=lambda e: (e.date, e.activity_id), reverse=True)

    payload = CoveragePayload(
        covered_through=covered.isoformat() if covered else None,
        covered_through_label=format_short_day(covered) if covered else None,
        today=today.isoformat(),
        is_stale=(covered is None or covered < today),
        last_sync_at=last_sync_at,
        excluded_recordings=excluded,
        excluded_hours=round(raw_seconds_total / 3600.0, 1),
    )
    return covered, payload
