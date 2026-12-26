"""Actual intensity alongside volume; unlike units are never added together.

Imported TSS > imported hrTSS > imported TRIMP > zone-weighted TRIMP estimate > sRPE.
The estimate uses moving minutes weighted 1–5 by stored HR-zone percentages. It is
not exact Edwards TRIMP: our Z1 includes HR below 50% max and zone percentages are
sample-based, not measured moving seconds. No thresholds or power are invented.

Method references:
https://help.trainingpeaks.com/hc/en-us/articles/204071944
https://www.frontiersin.org/journals/physiology/articles/10.3389/fphys.2020.00480/full
Imported scores are read from explicit row fields or persisted raw_json, never
from Strava suffer_score. sRPE uses the existing perceived_exertion (0–10) field.
"""

import json
import math
from datetime import date

from ..recording_quality import gate_duration
from .adapters import _hr_zone_pct
from .aggregation import monday_of, week_range

METHODS = ("tss", "hrtss", "trimp", "zone_trimp", "srpe")
NOTE = (
    "Actual sessions only. Stress uses TSS → hrTSS → TRIMP → zone TRIMP estimate → sRPE; "
    "totals use separate scales and must not be added or compared across methods. "
    "Zone minutes are estimates from moving time × HR sample percentages. "
    "Z1–Z2 / Z3 / Z4–Z5 use max-HR zones, not measured physiological thresholds; "
    "80/20 is context, not a pass/fail target. Missing intensity is unknown, not easy."
)


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def score(row, minutes, zones):
    try:
        raw = json.loads(row.get("raw_json") or "{}")
    except (TypeError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    for method, keys in (
        ("tss", ("tss", "TSS")),
        ("hrtss", ("hrtss", "hrTSS")),
        ("trimp", ("trimp", "TRIMP")),
    ):
        for source in (row, raw):
            for key in keys:
                value = number(source.get(key))
                if value is not None:
                    return method, value
    if zones:
        return "zone_trimp", minutes * sum(i * zones[f"Z{i}"] for i in range(1, 6)) / 100
    rpe = number(row.get("perceived_exertion"))
    if rpe is not None and rpe <= 10:
        return "srpe", minutes * rpe
    return None, None


def weekly_intensity(rows: list[dict], today: date) -> dict:
    """Mode-filtered activity rows -> weekly actual stress, distribution and coverage."""
    buckets = {}
    for row in rows:
        row = gate_duration(row)
        try:
            day = date.fromisoformat(row.get("date"))
        except (TypeError, ValueError):
            continue
        seconds = number(row.get("moving_time_s"))
        if day > today or seconds is None or seconds <= 0:
            continue
        week = monday_of(day)
        bucket = buckets.setdefault(week, _empty(week, today))
        minutes = seconds / 60
        bucket["minutes"] += minutes
        bucket["activities"] += 1
        zones = _hr_zone_pct(row)
        if zones and not any(isinstance(row.get(f"hr_zone_{i}_pct"), bool) for i in range(1, 6)):
            scale = minutes / sum(zones.values())
            bucket["low_minutes"] += (zones["Z1"] + zones["Z2"]) * scale
            bucket["moderate_minutes"] += zones["Z3"] * scale
            bucket["high_minutes"] += (zones["Z4"] + zones["Z5"]) * scale
            bucket["zone_minutes"] += minutes
        else:
            zones = None
        method, value = score(row, minutes, zones)
        if method:
            bucket["stress"][method] = (bucket["stress"][method] or 0) + value
            bucket["sources"][method] += 1
            bucket["scored_minutes"] += minutes
    weeks = []
    for week in week_range(min(buckets), today) if buckets else []:
        b = buckets.get(week, _empty(week, today))
        b["unknown_minutes"] = max(0, b["minutes"] - b["zone_minutes"])
        b["zone_coverage_pct"] = 100 * b["zone_minutes"] / b["minutes"] if b["minutes"] else None
        b["stress_coverage_pct"] = (
            100 * b["scored_minutes"] / b["minutes"] if b["minutes"] else None
        )
        for group in ("low", "moderate", "high"):
            b[f"{group}_pct"] = (
                100 * b[f"{group}_minutes"] / b["zone_minutes"] if b["zone_minutes"] else None
            )
        weeks.append(b)
    return {"weeks": weeks, "note": NOTE}


def _empty(week, today):
    return {
        "week_start": week.isoformat(),
        "is_current": week == monday_of(today),
        "minutes": 0.0,
        "activities": 0,
        "zone_minutes": 0.0,
        "scored_minutes": 0.0,
        "low_minutes": 0.0,
        "moderate_minutes": 0.0,
        "high_minutes": 0.0,
        "stress": dict.fromkeys(METHODS),
        "sources": dict.fromkeys(METHODS, 0),
    }
