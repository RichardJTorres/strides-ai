"""Race build progress: race demand vs longest training sessions, and build vs past build.

Pure and deterministic: takes `today` and `covered_through` explicitly.
- Demand % compares the longest / most-climbing single session of the race's sport since
  T-24 Monday (excluding the race itself) against the race's distance and elevation.
- Weekly hours compare the mode's cardio sports from T-24 through T-0 (race week), with
  remaining planned days shown separately and aligned week-for-week against a past race build.
- No finish-time prediction and no "ready" verdict.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Literal, Optional

from pydantic import BaseModel

from ..activity_types import CYCLE_TYPES, RUN_TYPES
from ..compliance import SportGroup, classify_workout_type
from ..dates import parse_day
from ..recording_quality import gate_duration
from ..training_state import _counts_for_mode, _planned_hours, normalized_plan_row
from ..units import Quantity, UnitSystem, format_value
from .aggregation import monday_of

BUILD_WEEKS = 24  # T-24 through T-0 (25 weeks total)
CARDIO_TYPES = RUN_TYPES | CYCLE_TYPES


class RaceOption(BaseModel):
    entry_id: int
    date: str
    title: str
    kind: Literal["race", "event"]
    sport: Literal["run", "ride", "other"]
    distance_m: Optional[float] = None
    distance_formatted: Optional[str] = None
    elevation_m: Optional[float] = None
    elevation_formatted: Optional[str] = None
    has_linked_result: bool = False


class PeakSessionRef(BaseModel):
    activity_id: int
    date: str
    name: str
    value: float
    formatted: str


class PlannedPeakRef(BaseModel):
    entry_id: int
    date: str
    workout_type: str
    distance_m: float
    distance_formatted: str
    elevation_m: Optional[float] = None
    elevation_formatted: Optional[str] = None


class DemandMetric(BaseModel):
    race_value: Optional[float] = None
    race_formatted: Optional[str] = None
    done_value: Optional[float] = None
    done_formatted: Optional[str] = None
    pct: Optional[int] = None
    done_session: Optional[PeakSessionRef] = None
    missing_reason: Optional[str] = None


class RaceDemand(BaseModel):
    distance: DemandMetric
    elevation: DemandMetric
    biggest_planned: Optional[PlannedPeakRef] = None
    sentence: str


class BuildWeekPoint(BaseModel):
    t_week: int  # 24 down to 0 (T-24 .. T-0)
    label: str  # "T-24" .. "T-1", "Race"
    week_start: str
    status: Literal["covered", "partial", "not_synced", "future", "no_data"]
    actual_hours: Optional[float] = None
    planned_hours: Optional[float] = None
    baseline_hours: Optional[float] = None


class UnscoredPlannedEntry(BaseModel):
    entry_id: int
    date: str
    label: str
    week_label: str


class BuildComparisonSummary(BaseModel):
    baseline_entry_id: int
    baseline_title: str
    baseline_date: str
    span_label: Optional[str] = None  # e.g. "T-24 to T-14"
    comparable_weeks: int = 0
    current_avg_hours: Optional[float] = None
    baseline_avg_hours: Optional[float] = None
    current_longest_pct: Optional[int] = None
    baseline_longest_pct: Optional[int] = None
    sentence: str


class RaceBuildPayload(BaseModel):
    as_of: Optional[str] = None
    mode: str
    unit_system: str
    selected_race: Optional[RaceOption] = None
    selected_baseline: Optional[RaceOption] = None
    race_options: list[RaceOption] = []
    baseline_options: list[RaceOption] = []
    days_to_race: Optional[int] = None
    demand: Optional[RaceDemand] = None
    weeks: list[BuildWeekPoint] = []
    unscored_planned: list[UnscoredPlannedEntry] = []
    comparison: Optional[BuildComparisonSummary] = None
    methodology: str


def _mode_sport_types(mode: str) -> frozenset[str]:
    if mode == "running":
        return RUN_TYPES
    if mode == "cycling":
        return CYCLE_TYPES
    return CARDIO_TYPES


def _sport_types_for_race(sport: Literal["run", "ride", "other"]) -> frozenset[str]:
    if sport == "run":
        return RUN_TYPES
    if sport == "ride":
        return CYCLE_TYPES
    return CARDIO_TYPES


def _baseline_sport_matches(
    target_sport: Literal["run", "ride", "other"],
    candidate_sport: Literal["run", "ride", "other"],
) -> bool:
    """Only compare past builds of the same sport when the target race has a known sport."""
    if target_sport in ("run", "ride"):
        return candidate_sport == target_sport
    return True


def _finite_pos(val: object) -> Optional[float]:
    if (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and math.isfinite(val)
        and val > 0
    ):
        return float(val)
    return None


def _resolve_sport(entry: dict, act_by_id: dict[int, dict]) -> Literal["run", "ride", "other"]:
    raw = (entry.get("sport") or "").strip().lower()
    if raw in ("run", "ride"):
        return raw  # type: ignore[return-value]
    linked_id = entry.get("result_activity_id")
    if linked_id is not None and linked_id in act_by_id:
        st = act_by_id[linked_id].get("sport_type") or ""
        if st in RUN_TYPES:
            return "run"
        if st in CYCLE_TYPES:
            return "ride"
    return "other"


def _resolve_title(entry: dict, act_by_id: dict[int, dict]) -> str:
    raw = (entry.get("title") or "").strip()
    if raw.lower() not in ("", "race", "event"):
        return raw
    linked_id = entry.get("result_activity_id")
    if linked_id is not None and linked_id in act_by_id:
        act_name = (act_by_id[linked_id].get("name") or "").strip()
        if act_name:
            return act_name
    return raw or (entry.get("kind") or "Race").title()


def _to_option(entry: dict, act_by_id: dict[int, dict], units: UnitSystem) -> RaceOption:
    dist_km = _finite_pos(entry.get("distance_km"))
    dist_m = dist_km * 1000.0 if dist_km is not None else None
    elev_m = _finite_pos(entry.get("elevation_m"))
    linked_id = entry.get("result_activity_id")
    return RaceOption(
        entry_id=int(entry["id"]),
        date=str(entry["date"]),
        title=_resolve_title(entry, act_by_id),
        kind="event" if entry.get("kind") == "event" else "race",
        sport=_resolve_sport(entry, act_by_id),
        distance_m=round(dist_m, 1) if dist_m is not None else None,
        distance_formatted=(
            format_value(dist_m, Quantity.DISTANCE, units, decimals=0)
            if dist_m is not None
            else None
        ),
        elevation_m=round(elev_m, 1) if elev_m is not None else None,
        elevation_formatted=(
            format_value(elev_m, Quantity.ELEVATION, units, decimals=0)
            if elev_m is not None
            else None
        ),
        has_linked_result=bool(linked_id is not None and linked_id in act_by_id),
    )


def _format_short_date(iso: str) -> str:
    d = parse_day(iso)
    return f"{d:%b} {d.day}" if d else iso


def _longest_in_build(
    activity_rows: list[dict],
    sport: Literal["run", "ride", "other"],
    start_day: date,
    end_day: date,
    exclude_activity_id: Optional[int],
) -> tuple[Optional[dict], Optional[dict]]:
    """(max_distance_row, max_elevation_row) in [start_day, end_day] for `sport`."""
    types = _sport_types_for_race(sport)
    best_dist: Optional[dict] = None
    best_dist_val = 0.0
    best_elev: Optional[dict] = None
    best_elev_val = 0.0
    for r in activity_rows:
        if r.get("sport_type") not in types:
            continue
        if exclude_activity_id is not None and r.get("id") == exclude_activity_id:
            continue
        day = parse_day(r.get("date"))
        if day is None or not (start_day <= day <= end_day):
            continue
        d_val = _finite_pos(r.get("distance_m"))
        if d_val is not None and d_val > best_dist_val:
            best_dist_val = d_val
            best_dist = r
        e_val = _finite_pos(r.get("elevation_gain_m"))
        if e_val is not None and e_val > best_elev_val:
            best_elev_val = e_val
            best_elev = r
    return best_dist, best_elev


def _biggest_planned_workout(
    plan_rows: list[dict],
    sport: Literal["run", "ride", "other"],
    today: date,
    race_date: date,
    units: UnitSystem,
) -> Optional[PlannedPeakRef]:
    best: Optional[dict] = None
    best_km = 0.0
    for p in plan_rows:
        if p.get("kind") != "workout":
            continue
        p_day = parse_day(p.get("date"))
        if p_day is None or not (today <= p_day < race_date):
            continue
        group = classify_workout_type(p.get("workout_type"))
        if sport == "ride" and group is not SportGroup.RIDE:
            continue
        if sport == "run" and group is not SportGroup.RUN:
            continue
        if sport == "other" and group not in (SportGroup.RUN, SportGroup.RIDE):
            continue
        km = _finite_pos(p.get("distance_km"))
        if km is not None and km > best_km:
            best_km = km
            best = p
    if best is None:
        return None
    dist_m = best_km * 1000.0
    elev_m = _finite_pos(best.get("elevation_m"))
    return PlannedPeakRef(
        entry_id=int(best["id"]),
        date=str(best["date"]),
        workout_type=str(best.get("workout_type") or "Workout"),
        distance_m=round(dist_m, 1),
        distance_formatted=format_value(dist_m, Quantity.DISTANCE, units, decimals=0),
        elevation_m=round(elev_m, 1) if elev_m is not None else None,
        elevation_formatted=(
            format_value(elev_m, Quantity.ELEVATION, units, decimals=0)
            if elev_m is not None
            else None
        ),
    )


def build_race_build(
    activity_rows: list[dict],
    plan_rows: list[dict],
    mode: str,
    units: UnitSystem,
    today: date,
    covered_through: Optional[date],
    *,
    entry_id: Optional[int] = None,
    baseline_id: Optional[int] = None,
) -> RaceBuildPayload:
    """Build race demand and T-24..T-0 weekly comparison against a past race build."""
    units = UnitSystem.parse(units)
    methodology = (
        "Demand compares your longest single session and biggest single-session climb in the "
        "race's sport since T-24 Monday (excluding race day) against the race's calendar "
        "distance and elevation. Weekly hours use the active mode's sports with unreliable "
        "recordings excluded; planned hours sum entries with a duration on remaining days "
        "(entries without a duration are listed, never guessed). No finish-time prediction "
        "or readiness verdict is claimed."
    )

    gated_rows = [gate_duration(r) for r in activity_rows]
    act_by_id = {int(r["id"]): r for r in gated_rows if r.get("id") is not None}

    race_entries = [
        p
        for p in plan_rows
        if p.get("kind") in ("race", "event") and parse_day(p.get("date")) is not None
    ]
    upcoming_entries = sorted(
        (p for p in race_entries if parse_day(p["date"]) >= today),  # type: ignore[operator]
        key=lambda p: (p["date"], p["id"]),
    )
    past_entries = sorted(
        (p for p in race_entries if parse_day(p["date"]) < today),  # type: ignore[operator]
        key=lambda p: (p["date"], p["id"]),
        reverse=True,
    )

    race_options = [_to_option(p, act_by_id, units) for p in upcoming_entries]

    # Select target race
    selected_entry: Optional[dict] = None
    if entry_id is not None:
        selected_entry = next((p for p in race_entries if p.get("id") == entry_id), None)
    else:
        with_dist = [p for p in upcoming_entries if _finite_pos(p.get("distance_km")) is not None]
        selected_entry = (
            with_dist[0] if with_dist else (upcoming_entries[0] if upcoming_entries else None)
        )

    if selected_entry is None:
        return RaceBuildPayload(
            as_of=covered_through.isoformat() if covered_through else None,
            mode=mode,
            unit_system=units.value,
            race_options=race_options,
            baseline_options=[],
            methodology=methodology,
        )

    selected_opt = _to_option(selected_entry, act_by_id, units)
    compatible_past = [
        p
        for p in past_entries
        if p.get("id") != selected_entry.get("id")
        and _baseline_sport_matches(selected_opt.sport, _resolve_sport(p, act_by_id))
    ]
    baseline_options = [_to_option(p, act_by_id, units) for p in compatible_past]
    race_date = parse_day(selected_entry["date"])
    assert race_date is not None
    race_monday = monday_of(race_date)
    t24_monday = race_monday - timedelta(weeks=BUILD_WEEKS)
    days_to_race = (race_date - today).days

    # Select past baseline (same sport as target race)
    baseline_entry: Optional[dict] = None
    if baseline_id == 0:
        baseline_entry = None
    elif baseline_id is not None:
        baseline_entry = next((p for p in compatible_past if p.get("id") == baseline_id), None)
    else:
        # Default baseline = same-sport past race whose linked result has the longest moving time.
        linked_past = []
        for p in compatible_past:
            if p.get("kind") != "race":
                continue
            lid = p.get("result_activity_id")
            act = act_by_id.get(lid) if lid is not None else None
            mt = _finite_pos(act.get("moving_time_s")) if act else None
            if mt is not None:
                linked_past.append((mt, p["date"], p))
        if linked_past:
            linked_past.sort(key=lambda item: (item[0], item[1]), reverse=True)
            baseline_entry = linked_past[0][2]
        else:
            past_races = [
                p
                for p in compatible_past
                if p.get("kind") == "race" and _finite_pos(p.get("distance_km"))
            ]
            baseline_entry = past_races[0] if past_races else None

    baseline_opt = _to_option(baseline_entry, act_by_id, units) if baseline_entry else None

    # ── Demand metrics ────────────────────────────────────────────────────────
    demand_end = (
        min(covered_through, race_date - timedelta(days=1)) if covered_through is not None else None
    )
    if demand_end is not None and demand_end >= t24_monday:
        best_dist_row, best_elev_row = _longest_in_build(
            gated_rows,
            selected_opt.sport,
            t24_monday,
            demand_end,
            selected_entry.get("result_activity_id"),
        )
    else:
        best_dist_row, best_elev_row = None, None

    race_dist_m = selected_opt.distance_m
    done_dist_m = _finite_pos(best_dist_row.get("distance_m")) if best_dist_row else None
    dist_pct = (
        round(done_dist_m / race_dist_m * 100)
        if race_dist_m is not None and done_dist_m is not None
        else None
    )
    dist_metric = DemandMetric(
        race_value=race_dist_m,
        race_formatted=(
            format_value(race_dist_m, Quantity.DISTANCE, units, decimals=0)
            if race_dist_m is not None
            else None
        ),
        done_value=round(done_dist_m, 1) if done_dist_m is not None else None,
        done_formatted=(
            format_value(done_dist_m, Quantity.DISTANCE, units, decimals=1)
            if done_dist_m is not None
            else None
        ),
        pct=dist_pct,
        done_session=(
            PeakSessionRef(
                activity_id=int(best_dist_row["id"]),
                date=str(best_dist_row["date"]),
                name=str(best_dist_row.get("name") or "Activity"),
                value=round(done_dist_m, 1),
                formatted=format_value(done_dist_m, Quantity.DISTANCE, units, decimals=1),
            )
            if best_dist_row and done_dist_m is not None
            else None
        ),
        missing_reason=(
            "Distance not set on the calendar"
            if race_dist_m is None
            else ("No sessions in this build yet" if done_dist_m is None else None)
        ),
    )

    race_elev_m = selected_opt.elevation_m
    done_elev_m = _finite_pos(best_elev_row.get("elevation_gain_m")) if best_elev_row else None
    elev_pct = (
        round(done_elev_m / race_elev_m * 100)
        if race_elev_m is not None and done_elev_m is not None
        else None
    )
    elev_metric = DemandMetric(
        race_value=race_elev_m,
        race_formatted=(
            format_value(race_elev_m, Quantity.ELEVATION, units, decimals=0)
            if race_elev_m is not None
            else None
        ),
        done_value=round(done_elev_m, 1) if done_elev_m is not None else None,
        done_formatted=(
            format_value(done_elev_m, Quantity.ELEVATION, units, decimals=0)
            if done_elev_m is not None
            else None
        ),
        pct=elev_pct,
        done_session=(
            PeakSessionRef(
                activity_id=int(best_elev_row["id"]),
                date=str(best_elev_row["date"]),
                name=str(best_elev_row.get("name") or "Activity"),
                value=round(done_elev_m, 1),
                formatted=format_value(done_elev_m, Quantity.ELEVATION, units, decimals=0),
            )
            if best_elev_row and done_elev_m is not None
            else None
        ),
        missing_reason=(
            "Climbing not set on the calendar"
            if race_elev_m is None
            else ("No climbing sessions in this build yet" if done_elev_m is None else None)
        ),
    )

    biggest_planned = _biggest_planned_workout(
        plan_rows, selected_opt.sport, today, race_date, units
    )

    sport_noun = (
        "ride"
        if selected_opt.sport == "ride"
        else ("run" if selected_opt.sport == "run" else "session")
    )
    demand_bits: list[str] = []
    if dist_metric.pct is not None:
        demand_bits.append(
            f"longest {sport_noun} {dist_metric.done_formatted} of {dist_metric.race_formatted} ({dist_metric.pct}%)"
        )
    elif dist_metric.race_formatted is None:
        demand_bits.append("race distance not set on the calendar")
    else:
        demand_bits.append(
            f"no {sport_noun}s logged in this build yet (target {dist_metric.race_formatted})"
        )

    if elev_metric.pct is not None:
        demand_bits.append(
            f"biggest climb {elev_metric.done_formatted} of {elev_metric.race_formatted} ({elev_metric.pct}%)"
        )
    elif elev_metric.race_formatted is None:
        demand_bits.append("climbing not set on the calendar")
    else:
        demand_bits.append(f"no climbing logged yet (target {elev_metric.race_formatted})")

    if biggest_planned is not None:
        demand_bits.append(
            f"biggest still planned: {biggest_planned.distance_formatted} on "
            f"{_format_short_date(biggest_planned.date)}"
        )

    demand_sentence = f"In this build for {selected_opt.title}: " + "; ".join(demand_bits) + "."
    demand = RaceDemand(
        distance=dist_metric,
        elevation=elev_metric,
        biggest_planned=biggest_planned,
        sentence=demand_sentence,
    )

    # ── Weekly hours series (T-24 .. T-0) ─────────────────────────────────────
    mode_types = _mode_sport_types(mode)
    hours_by_week: dict[date, float] = defaultdict(float)
    first_mode_date: Optional[date] = None
    # Track daily hours for `today` so logging today's planned session never double-counts.
    today_actual_hours = 0.0
    for r in gated_rows:
        if r.get("sport_type") not in mode_types:
            continue
        day = parse_day(r.get("date"))
        if day is None:
            continue
        if first_mode_date is None or day < first_mode_date:
            first_mode_date = day
        mt = _finite_pos(r.get("moving_time_s"))
        if mt is not None:
            hrs = mt / 3600.0
            hours_by_week[monday_of(day)] += hrs
            if covered_through is not None and day == today and day <= covered_through:
                today_actual_hours += hrs

    # Planned hours on remaining days (>= today) inside [t24_monday, race_monday + 6]
    build_end = race_monday + timedelta(days=6)
    planned_future_by_week: dict[date, float] = defaultdict(float)
    planned_today_hours = 0.0
    has_planned_duration_week: set[date] = set()
    unscored_planned: list[UnscoredPlannedEntry] = []

    for raw_p in plan_rows:
        p = normalized_plan_row(raw_p)
        p_day = parse_day(p.get("date"))
        if p_day is None or not (max(today, t24_monday) <= p_day <= build_end):
            continue
        if p.get("kind") in ("rest", "travel", "other"):
            continue
        if not _counts_for_mode(p.get("workout_type"), mode):
            continue
        wk = monday_of(p_day)
        t_k = (race_monday - wk).days // 7
        wk_label = "Race" if t_k == 0 else f"T-{t_k}"
        hrs = _planned_hours(p)
        if hrs is None:
            if (p.get("intensity") or "").lower() != "rest":
                label = (p.get("title") or "").strip() or str(
                    p.get("workout_type") or p.get("kind") or "Entry"
                )
                unscored_planned.append(
                    UnscoredPlannedEntry(
                        entry_id=int(p.get("id") or 0),
                        date=p_day.isoformat(),
                        label=label,
                        week_label=wk_label,
                    )
                )
            continue
        if p_day == today:
            planned_today_hours += hrs
        else:
            planned_future_by_week[wk] += hrs
            has_planned_duration_week.add(wk)

    planned_by_week: dict[date, float] = dict(planned_future_by_week)
    today_remaining = max(0.0, planned_today_hours - today_actual_hours)
    if today_remaining > 0:
        today_wk = monday_of(today)
        planned_by_week[today_wk] = planned_by_week.get(today_wk, 0.0) + today_remaining
        has_planned_duration_week.add(today_wk)

    base_date = parse_day(baseline_entry["date"]) if baseline_entry else None
    base_monday = monday_of(base_date) if base_date else None

    weeks: list[BuildWeekPoint] = []
    for k in range(BUILD_WEEKS, -1, -1):
        wk = race_monday - timedelta(weeks=k)
        wk_end = wk + timedelta(days=6)
        label = "Race" if k == 0 else f"T-{k}"

        if wk > today:
            status: Literal["covered", "partial", "not_synced", "future", "no_data"] = "future"
            actual_h: Optional[float] = None
        elif covered_through is None or wk > covered_through:
            status = "not_synced"
            actual_h = None
        elif wk_end <= covered_through:
            if first_mode_date is None or wk_end < first_mode_date:
                status = "no_data"
                actual_h = None
            else:
                status = "covered"
                actual_h = round(hours_by_week.get(wk, 0.0), 2)
        else:
            status = "partial"
            actual_h = round(hours_by_week.get(wk, 0.0), 2)

        planned_h: Optional[float] = None
        if wk_end >= today and wk in has_planned_duration_week:
            planned_h = round(planned_by_week[wk], 2)

        base_h: Optional[float] = None
        if base_monday is not None:
            bwk = base_monday - timedelta(weeks=k)
            bwk_end = bwk + timedelta(days=6)
            if first_mode_date is not None and bwk_end >= first_mode_date:
                base_h = round(hours_by_week.get(bwk, 0.0), 2)

        weeks.append(
            BuildWeekPoint(
                t_week=k,
                label=label,
                week_start=wk.isoformat(),
                status=status,
                actual_hours=actual_h,
                planned_hours=planned_h,
                baseline_hours=base_h,
            )
        )

    # ── Comparison summary vs baseline ────────────────────────────────────────
    comparison: Optional[BuildComparisonSummary] = None
    if (
        baseline_opt is not None
        and baseline_entry is not None
        and base_date is not None
        and base_monday is not None
    ):
        comp_weeks = [
            w
            for w in weeks
            if w.status == "covered" and w.actual_hours is not None and w.baseline_hours is not None
        ]
        if comp_weeks:
            span_start_t = comp_weeks[0].t_week
            span_end_t = comp_weeks[-1].t_week
            start_lbl = "Race" if span_start_t == 0 else f"T-{span_start_t}"
            end_lbl = "Race" if span_end_t == 0 else f"T-{span_end_t}"
            span_label = start_lbl if span_start_t == span_end_t else f"{start_lbl} to {end_lbl}"
            cur_avg = round(
                sum(w.actual_hours for w in comp_weeks if w.actual_hours is not None)
                / len(comp_weeks),
                1,
            )
            base_avg = round(
                sum(w.baseline_hours for w in comp_weeks if w.baseline_hours is not None)
                / len(comp_weeks),
                1,
            )
        else:
            span_label = None
            span_end_t = None
            cur_avg = None
            base_avg = None

        # Baseline longest session as % of baseline race distance at the same point in the build
        base_longest_pct: Optional[int] = None
        if baseline_opt.distance_m is not None and span_end_t is not None:
            base_t24 = base_monday - timedelta(weeks=BUILD_WEEKS)
            base_cutoff = min(
                base_date - timedelta(days=1),
                base_monday - timedelta(weeks=span_end_t) + timedelta(days=6),
            )
            if base_cutoff >= base_t24:
                b_dist_row, _ = _longest_in_build(
                    gated_rows,
                    baseline_opt.sport,
                    base_t24,
                    base_cutoff,
                    baseline_entry.get("result_activity_id"),
                )
                b_dist_m = _finite_pos(b_dist_row.get("distance_m")) if b_dist_row else None
                if b_dist_m is not None:
                    base_longest_pct = round(b_dist_m / baseline_opt.distance_m * 100)

        if span_label is not None and cur_avg is not None and base_avg is not None:
            parts = [
                f"{span_label}: averaging {cur_avg:.1f} vs {base_avg:.1f} h/week in your {baseline_opt.title} build"
            ]
            if dist_pct is not None and base_longest_pct is not None:
                parts.append(f"longest session {dist_pct}% vs {base_longest_pct}% of race distance")
            elif dist_pct is not None:
                parts.append(f"longest session {dist_pct}% of race distance")
            comp_sentence = "; ".join(parts) + "."
        else:
            comp_sentence = (
                f"No full overlapping weeks yet to compare against your {baseline_opt.title} build."
            )

        comparison = BuildComparisonSummary(
            baseline_entry_id=baseline_opt.entry_id,
            baseline_title=baseline_opt.title,
            baseline_date=baseline_opt.date,
            span_label=span_label,
            comparable_weeks=len(comp_weeks),
            current_avg_hours=cur_avg,
            baseline_avg_hours=base_avg,
            current_longest_pct=dist_pct,
            baseline_longest_pct=base_longest_pct,
            sentence=comp_sentence,
        )

    return RaceBuildPayload(
        as_of=covered_through.isoformat() if covered_through else None,
        mode=mode,
        unit_system=units.value,
        selected_race=selected_opt,
        selected_baseline=baseline_opt,
        race_options=race_options,
        baseline_options=baseline_options,
        days_to_race=days_to_race,
        demand=demand,
        weeks=weeks,
        unscored_planned=unscored_planned,
        comparison=comparison,
        methodology=methodology,
    )
