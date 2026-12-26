"""Detect and gate recordings whose moving time is unreliable (e.g. unpaused rides).

Some outdoor rides are recorded without auto-pause or manual stops, so `moving_time_s` equals
`elapsed_time_s` across hours of standing around, yielding an implausibly low average speed.
Those recordings inflate weekly training hours, ATL/CTL load, and intensity shares, while their
GPS distance and elevation gain remain valid.

Same pattern as `strides_ai/decoupling.py`: stored DB rows are never mutated; callers pass rows
through `gate_duration(row)` which returns a shallow copy with duration-dependent fields set to
None and `duration_na_reason` set.
"""

from __future__ import annotations

import math

OUTDOOR_RIDE_TYPES = frozenset({"Ride", "GravelRide"})
UNPAUSED_RIDE_MIN_SPEED_MS = 2.5  # 5.6 mph / 9.0 km/h

DURATION_NA_LABELS = {
    "unpaused_ride": (
        "moving time equals elapsed time at under 5.6 mph (likely an unpaused recording)"
    ),
}

_GATED_FIELDS = (
    "moving_time_s",
    "avg_pace_s_per_km",
    "hr_zone_1_pct",
    "hr_zone_2_pct",
    "hr_zone_3_pct",
    "hr_zone_4_pct",
    "hr_zone_5_pct",
    "suffer_score",
)


def _finite_number(val: object) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    return float(val) if math.isfinite(val) else None


def duration_validity(row: dict) -> tuple[bool, str | None]:
    """(True, None) when `row`'s duration is usable, else (False, reason).

    Rule: outdoor ride (`Ride` or `GravelRide`), positive `moving_time_s` equal to
    `elapsed_time_s` (no pauses recorded), and average speed under 2.5 m/s (5.6 mph).
    Missing `elapsed_time_s` or `distance_m` never invalidates a row on its own.
    """
    if (row.get("sport_type") or "") not in OUTDOOR_RIDE_TYPES:
        return True, None
    moving = _finite_number(row.get("moving_time_s"))
    elapsed = _finite_number(row.get("elapsed_time_s"))
    if moving is None or elapsed is None or moving <= 0 or elapsed <= 0:
        return True, None
    if moving != elapsed:
        return True, None
    dist = _finite_number(row.get("distance_m"))
    if dist is None or dist < 0:
        return True, None
    if (dist / moving) < UNPAUSED_RIDE_MIN_SPEED_MS:
        return False, "unpaused_ride"
    return True, None


def gate_duration(row: dict) -> dict:
    """`row` with unreliable duration-derived fields replaced by None and `duration_na_reason` set.

    Distance and elevation gain are preserved. Valid rows (or rows with no moving time) return
    `row` itself. Never mutates its argument.
    """
    if row.get("moving_time_s") is None:
        return row
    ok, reason = duration_validity(row)
    if ok:
        return row
    gated = {**row, "duration_na_reason": reason}
    for field in _GATED_FIELDS:
        gated[field] = None
    return gated


def duration_na_text(row: dict) -> str | None:
    """Human-readable exclusion explanation when `row` was gated, else None."""
    reason = row.get("duration_na_reason")
    return DURATION_NA_LABELS.get(reason) if reason else None
