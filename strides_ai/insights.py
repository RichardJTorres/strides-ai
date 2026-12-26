"""Deterministic training digest and rule-based flags used by the coach prompt.

All numbers come from `build_digest` (pure, deterministic, `today` explicit).

Windows (complete Monday-Sunday weeks, the in-progress week excluded from trend math):
  recent   = the 4 full weeks before the current week
  baseline = the 8 full weeks before that
"""

from datetime import date, timedelta
from typing import Callable, Optional

from .activity_types import CYCLE_TYPES, RUN_TYPES
from .analytics import cardio
from .analytics.adapters import to_cardio_analytics
from .analytics.aggregation import monday_of
from .analytics.models import CardioAnalyticsActivity
from .compliance import compliance_for_range, summarize_compliance
from .training_state import (
    ACWR_HIGH,
    ACWR_LOW,
    RAMP_HIGH,
    RAMP_MEDIAN_WEEKS,
    REFERENCE_BASIS,
    TrainingState,
    is_race_week_entry,
    week_series,
)
from .units import (
    Quantity,
    UnitSystem,
    convert,
    unit_label,
)

RECENT_WEEKS = 4
BASELINE_WEEKS = 8
MIN_ACTIVITIES = 6
MIN_ACTIVE_WEEKS = 3
FLAT_PCT = 3.0  # |delta| below this is "flat"
FLAT_PP = 1.0  # same, for percentage-point metrics
COMPLIANCE_LOOKBACK_DAYS = 14
UPCOMING_DAYS = 14


# ── Digest ──────────────────────────────────────────────────────────────────────


def _metric(
    id: str,
    label: str,
    group: str,
    value: Optional[float],
    fmt: Callable[[float], str],
    baseline: Optional[float] = None,
    *,
    pct_points: bool = False,
) -> Optional[dict]:
    """One digest entry, or None when there's no value (never zero-filled)."""
    if value is None:
        return None
    delta = delta_pct = None
    if baseline is not None:
        delta = round(value - baseline, 3)
        if not pct_points and baseline > 0:
            delta_pct = round(100 * (value - baseline) / baseline, 1)
    if delta_pct is not None:
        direction = "flat" if abs(delta_pct) < FLAT_PCT else ("up" if delta_pct > 0 else "down")
    elif delta is not None:
        direction = "flat" if abs(delta) < FLAT_PP else ("up" if delta > 0 else "down")
    else:
        direction = None
    return {
        "id": id,
        "label": label,
        "group": group,
        "value": round(value, 3),
        "formatted": fmt(value),
        "baseline": None if baseline is None else round(baseline, 3),
        "baseline_formatted": None if baseline is None else fmt(baseline),
        "delta": delta,
        "delta_pct": delta_pct,
        "direction": direction,
    }


def _in(a: CardioAnalyticsActivity, start: date, end: date) -> bool:
    """start inclusive, end exclusive."""
    return start <= a.date < end


def _avg(values: list[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def _weekly_avg(acts: list[CardioAnalyticsActivity], getter, start: date, weeks: int) -> float:
    end = start + timedelta(weeks=weeks)
    return sum(getter(a) for a in acts if _in(a, start, end)) / weeks


def _active_days_per_week(acts: list[CardioAnalyticsActivity], start: date, weeks: int) -> float:
    end = start + timedelta(weeks=weeks)
    return len({a.date for a in acts if _in(a, start, end)}) / weeks


def _longest_gap_days(dates: list[date], since: date, today: date) -> int:
    """Longest run of consecutive days with no activity between `since` and `today`."""
    active = sorted({d for d in dates if since <= d <= today})
    points = [since - timedelta(days=1), *active, today + timedelta(days=1)]
    return max((b - a).days - 1 for a, b in zip(points, points[1:]))


def _mean_in_windows(
    points: list[tuple[date, float]], recent: tuple[date, date], base: tuple[date, date]
) -> tuple[Optional[float], Optional[float]]:
    r = [v for d, v in points if recent[0] <= d < recent[1]]
    b = [v for d, v in points if base[0] <= d < base[1]]
    return _avg(r), _avg(b)


def _quality_metrics(
    acts: list[CardioAnalyticsActivity],
    unit: str,
    today: date,
    recent: tuple[date, date],
    base: tuple[date, date],
    units: UnitSystem,
    prefix: str,
    tag: str,
) -> tuple[list[dict], list[str]]:
    """Intensity distribution and efficiency/durability trends for one activity set."""
    out: list[Optional[dict]] = []
    missing: list[str] = []
    pct = lambda v: f"{v:.0f}%"

    zones = cardio.compute_hr_zone_trend(acts, unit, today)
    if zones.available:
        easy, hard = [], []
        for p in zones.data:
            wk = date.fromisoformat(p.week)
            if p.is_current:
                continue
            easy.append((wk, p.values["Z1"] + p.values["Z2"]))
            hard.append((wk, p.values["Z4"] + p.values["Z5"]))
        for key, label, pts in (
            ("easy_share", "Easy (Z1-Z2)", easy),
            ("hard_share", "Hard (Z4-Z5)", hard),
        ):
            r, b = _mean_in_windows(pts, recent, base)
            out.append(
                _metric(
                    f"intensity.{prefix}{key}",
                    f"{tag}{label} time share",
                    "intensity",
                    r,
                    pct,
                    b,
                    pct_points=True,
                )
            )
    else:
        missing.append(f"intensity.{prefix}hr_zones")

    decoupling = cardio.compute_cardiac_decoupling_trend(acts, unit, today)
    if decoupling.available:
        pts = [(date.fromisoformat(p.date), p.value) for p in decoupling.data]
        r, b = _mean_in_windows(pts, recent, base)
        out.append(
            _metric(
                f"efficiency.{prefix}decoupling",
                f"{tag}Cardiac decoupling",
                "efficiency",
                r,
                lambda v: f"{v:.1f}%",
                b,
                pct_points=True,
            )
        )
    else:
        missing.append(f"efficiency.{prefix}decoupling")

    # Speed per heartbeat means nothing on a bike: no metric, and not listed as "missing data".
    rides_only = bool(acts) and all(a.sport_type in CYCLE_TYPES for a in acts)
    aerobic = None if rides_only else cardio.compute_aerobic_efficiency(acts, unit, today)
    if aerobic is None:
        pass
    elif aerobic.available:
        pts = [(date.fromisoformat(p.date), p.value) for p in aerobic.scatter]
        r, b = _mean_in_windows(pts, recent, base)
        out.append(
            _metric(
                f"efficiency.{prefix}aerobic",
                f"{tag}Aerobic efficiency",
                "efficiency",
                r,
                lambda v: f"{v:.2f}",
                b,
            )
        )
    else:
        missing.append(f"efficiency.{prefix}aerobic")

    fade = cardio.compute_pace_fade_trend(acts, unit, today)
    if fade.available:
        pts = [(date.fromisoformat(p.date), p.value) for p in fade.data]
        r, b = _mean_in_windows(pts, recent, base)
        out.append(
            _metric(
                f"efficiency.{prefix}pace_fade",
                f"{tag}Pace fade",
                "efficiency",
                r,
                lambda v: f"{v:+.0f} s/{'mi' if unit == 'miles' else 'km'}",
                b,
                pct_points=True,
            )
        )
    return [m for m in out if m], missing


def build_digest(
    rows: list[dict],
    mode: str,
    units: UnitSystem,
    today: date,
    plan_rows: Optional[list[dict]] = None,
    races: Optional[list[dict]] = None,
    state: Optional[TrainingState] = None,
    compliance_rows: Optional[list[dict]] = None,
) -> dict:
    """DB activity rows -> deterministic digest. Same inputs always produce the same output.

    `rows` are the mode's activities. `compliance_rows` are ALL activities, used only to score
    plan adherence (see compliance.compliance_for_range); it defaults to `rows`.

    `state` (see training_state.py) adds the forward-looking `plan.*` metrics and the `upcoming`
    context so the readout is written against the calendar, not just the past."""
    units = UnitSystem.parse(units)
    unit = "miles" if units is UnitSystem.IMPERIAL else "km"
    acts = to_cardio_analytics(rows)

    cm = monday_of(today)
    recent = (cm - timedelta(weeks=RECENT_WEEKS), cm)
    base = (recent[0] - timedelta(weeks=BASELINE_WEEKS), recent[0])
    active_weeks = len({monday_of(a.date) for a in acts if a.date < cm})
    sufficient = len(acts) >= MIN_ACTIVITIES and active_weeks >= MIN_ACTIVE_WEEKS

    digest: dict = {
        "mode": mode,
        "unit_system": units.value,
        "as_of": today.isoformat(),
        "windows": {
            "recent": [recent[0].isoformat(), (recent[1] - timedelta(days=1)).isoformat()],
            "baseline": [base[0].isoformat(), (base[1] - timedelta(days=1)).isoformat()],
        },
        "sufficient": sufficient,
        "activity_count": len(acts),
        "metrics": [],
        "flags": [],
        "missing": [],
        "context": {"next_race": None, "compliance": None, "upcoming": None},
    }
    if not sufficient:
        return digest

    dist_u = lambda v: f"{v:.1f} {unit_label(Quantity.DISTANCE, units)}"
    elev_u = lambda v: f"{v:.0f} {unit_label(Quantity.ELEVATION, units)}"
    hours = lambda v: f"{v:.1f} h"
    metrics: list[Optional[dict]] = []

    def dist_of(a):  # distance in the athlete's display unit
        return convert(a.distance_m or 0.0, Quantity.DISTANCE, units)

    def hrs(a):
        return (a.moving_time_s or 0) / 3600.0

    # Volume
    metrics.append(
        _metric(
            "volume.distance",
            "Avg weekly distance",
            "volume",
            _weekly_avg(acts, dist_of, recent[0], RECENT_WEEKS),
            dist_u,
            _weekly_avg(acts, dist_of, base[0], BASELINE_WEEKS),
        )
    )
    metrics.append(
        _metric(
            "volume.time",
            "Avg weekly training time",
            "volume",
            _weekly_avg(acts, hrs, recent[0], RECENT_WEEKS),
            hours,
            _weekly_avg(acts, hrs, base[0], BASELINE_WEEKS),
        )
    )
    # Same ramp rule as the coach's Training State (training_state.week_series: moving time vs the
    # mean of recent normal weeks, off weeks set aside), so the dashboard and the coach cannot
    # disagree about a ramp. Two median windows back, so each prior week has its own off verdict.
    last_week = cm - timedelta(weeks=1)
    first_week = max(
        monday_of(min(a.date for a in acts)), last_week - timedelta(weeks=2 * RAMP_MEDIAN_WEEKS)
    )
    span = [first_week + timedelta(weeks=k) for k in range((last_week - first_week).days // 7 + 1)]
    travel, race_weeks = set(), set()
    for p in plan_rows or []:
        try:
            wk = monday_of(date.fromisoformat(p.get("date") or ""))
        except ValueError:
            continue
        if p.get("kind") == "travel":
            travel.add(wk)
        elif is_race_week_entry(p):
            race_weeks.add(wk)
    last = week_series(
        [(w, _weekly_avg(acts, hrs, w, 1)) for w in span],
        travel_weeks=frozenset(travel),
        race_weeks=frozenset(race_weeks),
    )[-1]
    ramp = _metric(
        "volume.ramp",
        f"Last full week vs {REFERENCE_BASIS}",
        "volume",
        last["volume"],
        hours,
        last["baseline"],
    )
    if ramp:
        ramp["basis"] = REFERENCE_BASIS
        ramp["flags"] = last["flags"]
        ramp["off_reason"] = last["off_reason"]
    metrics.append(ramp)
    metrics.append(
        _metric(
            "volume.freq",
            "Active days per week",
            "volume",
            _active_days_per_week(acts, recent[0], RECENT_WEEKS),
            lambda v: f"{v:.1f}",
            _active_days_per_week(acts, base[0], BASELINE_WEEKS),
        )
    )
    recent_acts = [a for a in acts if _in(a, *recent)]
    if recent_acts:
        longest = max(recent_acts, key=lambda a: a.distance_m or 0.0)
        metrics.append(
            _metric("volume.longest", "Longest session (4 wk)", "volume", dist_of(longest), dist_u)
        )
    gap_start = max(today - timedelta(days=27), min(a.date for a in acts))
    gap = _longest_gap_days([a.date for a in acts], gap_start, today)
    metrics.append(
        _metric("volume.gap", "Longest rest gap (28 d)", "volume", gap, lambda v: f"{v:.0f} d")
    )
    wtd = sum(dist_of(a) for a in acts if cm <= a.date <= today)
    metrics.append(_metric("volume.wtd", "This week so far", "volume", wtd, dist_u))

    if mode == "hybrid":
        for sport, types, tag in (("run", RUN_TYPES, "Run"), ("ride", CYCLE_TYPES, "Ride")):
            sub = [a for a in acts if a.sport_type in types]
            if sub:
                metrics.append(
                    _metric(
                        f"volume.{sport}_distance",
                        f"{tag}: avg weekly distance",
                        "volume",
                        _weekly_avg(sub, dist_of, recent[0], RECENT_WEEKS),
                        dist_u,
                        _weekly_avg(sub, dist_of, base[0], BASELINE_WEEKS),
                    )
                )

    # Load (ATL/CTL are hours of moving time per day)
    load_u = lambda v: f"{v:.2f} h/day"
    atl_ctl = cardio.compute_atl_ctl(acts, unit, today)
    if atl_ctl.available and atl_ctl.data:
        by_date = {p.date: p for p in atl_ctl.data}
        latest = atl_ctl.data[-1]
        past = by_date.get((today - timedelta(days=28)).isoformat())
        metrics.append(
            _metric(
                "load.ctl",
                "Fitness (CTL, 42 d)",
                "load",
                latest.ctl,
                load_u,
                past.ctl if past else None,
            )
        )
        metrics.append(_metric("load.atl", "Fatigue (ATL, 7 d)", "load", latest.atl, load_u))
        metrics.append(
            _metric(
                "load.acwr",
                "Fatigue / fitness ratio",
                "load",
                latest.ratio,
                lambda v: f"{v:.2f}",
            )
        )
    else:
        digest["missing"].append("load")

    # Intensity / efficiency
    if mode == "hybrid":
        for prefix, types, tag in (("run_", RUN_TYPES, "Run: "), ("ride_", CYCLE_TYPES, "Ride: ")):
            sub = [a for a in acts if a.sport_type in types]
            q, missing = _quality_metrics(sub, unit, today, recent, base, units, prefix, tag)
            metrics.extend(q)
            digest["missing"].extend(missing)
    else:
        q, missing = _quality_metrics(acts, unit, today, recent, base, units, "", "")
        metrics.extend(q)
        digest["missing"].extend(missing)

    # Terrain
    if mode in ("cycling", "hybrid"):
        elev = lambda a: convert(a.elevation_gain_m or 0.0, Quantity.ELEVATION, units)
        metrics.append(
            _metric(
                "terrain.climb",
                "Avg weekly climbing",
                "terrain",
                _weekly_avg(acts, elev, recent[0], RECENT_WEEKS),
                elev_u,
                _weekly_avg(acts, elev, base[0], BASELINE_WEEKS),
            )
        )

    if state is not None:
        metrics.extend(_plan_metrics(state, hours))
    digest["metrics"] = [m for m in metrics if m]

    # Context: next race, recent plan compliance
    upcoming = sorted(
        (r for r in (races or []) if (r.get("date") or "") >= today.isoformat()),
        key=lambda r: r["date"],
    )
    if upcoming:
        r = upcoming[0]
        days_out = (date.fromisoformat(r["date"]) - today).days
        digest["context"]["next_race"] = {
            "name": r.get("name") or "Race",
            "date": r["date"],
            "days_out": days_out,
        }

    since = today - timedelta(days=COMPLIANCE_LOOKBACK_DAYS)
    days = compliance_for_range(
        plan_rows or [],
        rows if compliance_rows is None else compliance_rows,
        since,
        today,
        today,
        units,
    )
    if days:
        s = summarize_compliance(days)
        if s.total_scored:
            digest["context"]["compliance"] = {
                "window_days": COMPLIANCE_LOOKBACK_DAYS,
                "scored": s.total_scored,
                "completed": s.completed,
                "modified": s.modified,
                "missed": s.missed,
                "consistency_pct": s.consistency_pct,
            }

    if state is not None:
        digest["context"]["upcoming"] = _upcoming_context(
            state, plan_rows or [], today, units, dist_u
        )

    digest["flags"] = _flags(digest)
    return digest


def _plan_metrics(state: TrainingState, hours: Callable[[float], str]) -> list[Optional[dict]]:
    out: list[Optional[dict]] = []
    ratios = [p["ratio"] for p in state.projection[:UPCOMING_DAYS] if p["ratio"] is not None]
    if ratios:
        out.append(
            _metric(
                "plan.peak_ratio",
                "Peak projected fatigue/fitness ratio (next 14 d, as planned)",
                "plan",
                max(ratios),
                lambda v: f"{v:.2f}",
            )
        )
    nxt = next((w for w in state.weeks if not w["is_current"]), None)
    if nxt and nxt["ramp_pct"] is not None:
        base = nxt["volume"] / (1 + nxt["ramp_pct"] / 100) if nxt["ramp_pct"] > -100 else None
        out.append(
            _metric(
                "plan.next_week",
                f"Planned volume, week of {nxt['week_start']}",
                "plan",
                nxt["volume"],
                hours,
                base if base and base > 0 else None,
            )
        )
    return out


def _upcoming_context(
    state: TrainingState,
    plan_rows: list[dict],
    today: date,
    units: UnitSystem,
    dist_u: Callable[[float], str],
) -> dict:
    """What is already on the calendar: the model must work with it, never against it."""
    end = (today + timedelta(days=UPCOMING_DAYS)).isoformat()
    sessions = []
    for p in sorted(plan_rows, key=lambda p: p.get("date") or ""):
        d = p.get("date") or ""
        if not (today.isoformat() <= d <= end):
            continue
        km = p.get("distance_km")
        sessions.append(
            {
                "date": d,
                "workout_type": p.get("workout_type"),
                "distance": dist_u(convert(km * 1000.0, Quantity.DISTANCE, units)) if km else None,
                "intensity": p.get("intensity"),
            }
        )
    c = state.constraints
    return {
        "sessions": sessions,
        "blocked_days": c["blocked_days"],
        "race_dates": [r["date"] for r in c["races"]],
        "weeks": state.weeks,
        "conflicts": state.conflicts,
    }


def _get(digest: dict, metric_id: str) -> Optional[dict]:
    return next((m for m in digest["metrics"] if m["id"] == metric_id), None)


def _flags(digest: dict) -> list[dict]:
    """Rule-based callouts. Thresholds are deliberately simple and testable."""
    flags: list[dict] = []

    def add(id_, severity, text, ids):
        flags.append({"id": id_, "severity": severity, "text": text, "metric_ids": ids})

    ramp = _get(digest, "volume.ramp")
    if ramp and ramp["delta_pct"] is not None:
        flags_ = ramp.get("flags") or []
        if "ramp_high" in flags_:
            add(
                "ramp_high",
                "warning",
                f"Last full week was {ramp['delta_pct']:+.0f}% vs {ramp['basis']} "
                f"(screening line +{RAMP_HIGH:.0f}%).",
                ["volume.ramp"],
            )
        elif "ramp_elevated" in flags_:
            add(
                "ramp_elevated",
                "info",
                f"Last full week was {ramp['delta_pct']:+.0f}% vs {ramp['basis']}.",
                ["volume.ramp"],
            )

    dist = _get(digest, "volume.distance")
    if dist and dist["delta_pct"] is not None and dist["delta_pct"] <= -25:
        add(
            "volume_drop",
            "info",
            f"4-week volume is {dist['delta_pct']:.0f}% vs the prior 8-week baseline.",
            ["volume.distance"],
        )

    acwr = _get(digest, "load.acwr")
    if acwr:
        if acwr["value"] > ACWR_HIGH:
            add(  # context only: the ratio is not an injury predictor (training_state)
                "acwr_high",
                "info",
                f"Fatigue/fitness ratio is {acwr['value']:.2f} (>{ACWR_HIGH}): a recent big block.",
                ["load.acwr"],
            )
        elif acwr["value"] < ACWR_LOW:
            add(
                "acwr_low",
                "info",
                f"Fatigue/fitness ratio is {acwr['value']:.2f} (<{ACWR_LOW}): fresh or detraining.",
                ["load.acwr"],
            )

    gap = _get(digest, "volume.gap")
    if gap and gap["value"] >= 7:
        add(
            "long_gap",
            "warning",
            f"{gap['value']:.0f} consecutive days without activity in the last 28.",
            ["volume.gap"],
        )

    for m in digest["metrics"]:
        if m["id"].endswith("decoupling") and m["value"] > 5:
            add(
                "decoupling_high",
                "warning",
                f"{m['label']} averages {m['formatted']} (>5%): confirm steady aerobic efforts "
                "before interpreting this as aerobic drift; intervals and progressions do not qualify.",
                [m["id"]],
            )
        if m["id"].endswith("easy_share") and m["value"] < 70:
            add(
                "low_easy_share",
                "info",
                f"{m['label']} is {m['formatted']}, below the 70% that keeps most training easy.",
                [m["id"]],
            )

    race = digest["context"]["next_race"]
    if race and race["days_out"] <= 21:
        add("race_soon", "info", f"{race['name']} is {race['days_out']} days away.", [])

    up = digest["context"].get("upcoming")
    if up:
        hard = [c for c in up["conflicts"] if c["hard"]]
        if hard:
            add(
                "plan_conflict",
                "warning",
                f"{len(hard)} planned workout(s) sit on blocked-out or race days "
                f"(first: {hard[0]['date']}).",
                [],
            )
        soft = [c for c in up["conflicts"] if c["kind"] in ("ramp_high", "run_spike")]
        if soft:
            add("projected_overload", "info", soft[0]["detail"], [])

    comp = digest["context"]["compliance"]
    if comp and comp["consistency_pct"] is not None and comp["consistency_pct"] < 60:
        add(
            "plan_adherence_low",
            "info",
            f"Only {comp['consistency_pct']:.0f}% of scored planned workouts were done in the last {comp['window_days']} days.",
            [],
        )
    return flags
