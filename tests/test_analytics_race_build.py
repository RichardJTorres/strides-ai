"""Tests for strides_ai.analytics.race_build."""

import json
from datetime import date

import pytest

from strides_ai.analytics.race_build import build_race_build
from strides_ai.units import UnitSystem

TODAY = date(2026, 12, 24)
COVERED = date(2026, 12, 12)


def _act(
    i: int, d: str, sport: str, dist_m: float, elev_m: float, moving_s: int, name: str = "Session"
) -> dict:
    return {
        "id": i,
        "date": d,
        "name": name,
        "sport_type": sport,
        "distance_m": dist_m,
        "elevation_gain_m": elev_m,
        "moving_time_s": moving_s,
        "elapsed_time_s": moving_s + 60,
    }


def _race(
    i: int,
    d: str,
    title: str,
    *,
    sport: str = "ride",
    dist_km: float | None = 170.0,
    elev_m: float | None = 2000.0,
    result_activity_id: int | None = None,
) -> dict:
    return {
        "id": i,
        "date": d,
        "kind": "race",
        "title": title,
        "workout_type": f"{sport.title()} Race",
        "sport": sport,
        "distance_km": dist_km,
        "elevation_m": elev_m,
        "result_activity_id": result_activity_id,
    }


def test_no_upcoming_race_returns_empty_selection():
    res = build_race_build([], [], "hybrid", UnitSystem.IMPERIAL, TODAY, COVERED)
    assert res.selected_race is None
    assert res.demand is None
    assert res.weeks == []


def test_race_without_distance_or_climbing_is_null_never_zero():
    plan = [_race(1, "2027-03-13", "Mystery Race", dist_km=None, elev_m=None)]
    acts = [_act(10, "2026-11-15", "Ride", 50_000.0, 800.0, 7200)]
    res = build_race_build(acts, plan, "cycling", UnitSystem.IMPERIAL, TODAY, COVERED)
    assert res.demand is not None
    assert res.demand.distance.pct is None
    assert "not set on the calendar" in (res.demand.distance.missing_reason or "").lower()
    assert res.demand.elevation.pct is None
    assert "not set on the calendar" in (res.demand.elevation.missing_reason or "").lower()


def test_race_day_excluded_and_baseline_sport_and_title_inferred_from_linked_activity():
    # Past races stored as sport="other" and generic title="Race": sport & title inferred from
    # linked activities. A cycling target must only see/compare against past cycling races,
    # never a past trail run even if the run had a longer moving time.
    past_run_act = _act(500, "2026-04-18", "TrailRun", 50_000.0, 2400.0, 35_000, name="Squak 50k")
    past_long_run = _act(501, "2025-12-21", "TrailRun", 25_000.0, 1200.0, 14_400, name="Long Trail")
    past_ride_act = _act(600, "2026-08-24", "Ride", 87_000.0, 1100.0, 18_000, name="Gravel 55")

    # Target race on 2027-03-13 (100 km, 2000 m), plus an activity ON race day that must be excluded
    build_ride = _act(700, "2026-11-10", "Ride", 60_000.0, 1000.0, 10_800, name="Big Ride")
    race_day_ride = _act(701, "2027-03-13", "Ride", 100_000.0, 2000.0, 21_600, name="Race Day")

    plan = [
        _race(
            24,
            "2026-04-18",
            "Race",
            sport="other",
            dist_km=50.0,
            elev_m=2400.0,
            result_activity_id=500,
        ),
        _race(
            56,
            "2026-08-24",
            "Race",
            sport="other",
            dist_km=87.0,
            elev_m=1100.0,
            result_activity_id=600,
        ),
        _race(89, "2027-03-13", "Spring 100k", sport="ride", dist_km=100.0, elev_m=2000.0),
        _race(90, "2027-05-01", "Trail 50k", sport="run", dist_km=50.0, elev_m=2200.0),
    ]
    acts = [past_run_act, past_long_run, past_ride_act, build_ride, race_day_ride]

    # Cycling target -> only cycling baselines offered; defaults to Gravel 55 (not Squak 50k)
    res_ride = build_race_build(
        acts,
        plan,
        "hybrid",
        UnitSystem.METRIC,
        TODAY,
        date(2027, 3, 13),  # even if covered_through reaches race day, race day itself is excluded
    )
    assert res_ride.selected_race.entry_id == 89
    assert [b.entry_id for b in res_ride.baseline_options] == [56]
    assert res_ride.selected_baseline is not None
    assert res_ride.selected_baseline.entry_id == 56
    assert res_ride.selected_baseline.title == "Gravel 55"
    assert res_ride.selected_baseline.sport == "ride"
    assert res_ride.demand.distance.pct == 60  # 60 km, NOT 100 km from race day!
    assert res_ride.demand.elevation.pct == 50

    # Passing a cross-sport baseline_id (run race for ride target) is ignored
    res_cross = build_race_build(
        acts,
        plan,
        "hybrid",
        UnitSystem.METRIC,
        TODAY,
        COVERED,
        entry_id=89,
        baseline_id=24,
    )
    assert res_cross.selected_baseline is None
    assert res_cross.comparison is None

    # Running target -> only running baselines offered; infers Squak 50k title & sport="run"
    res_run = build_race_build(
        acts,
        plan,
        "hybrid",
        UnitSystem.METRIC,
        TODAY,
        COVERED,
        entry_id=90,
    )
    assert [b.entry_id for b in res_run.baseline_options] == [24]
    assert res_run.selected_baseline is not None
    assert res_run.selected_baseline.entry_id == 24
    assert res_run.selected_baseline.title == "Squak 50k"
    assert res_run.selected_baseline.sport == "run"


def test_planned_only_weeks_structured_duration_unscored_and_unsynced_gaps():
    plan = [
        _race(89, "2027-03-13", "Midsouth", sport="ride", dist_km=170.0, elev_m=2000.0),
        {
            "id": 90,
            "date": "2027-01-17",
            "kind": "workout",
            "workout_type": "Long Ride",
            "distance_km": 67.6,
            "duration_min": 240,
            "intensity": "moderate",
        },
        # Structured ride with no duration_min -> duration comes from structure (90 min)
        {
            "id": 91,
            "date": "2027-01-12",
            "kind": "workout",
            "workout_type": "Indoor Ride",
            "duration_min": None,
            "structure_json": json.dumps(
                {"blocks": [{"kind": "steady", "duration_s": 5400, "pct": 0.7}]}
            ),
        },
        # Planned workout with NO duration -> listed in unscored_planned, not guessed
        {
            "id": 92,
            "date": "2027-01-24",
            "kind": "workout",
            "workout_type": "Easy Ride",
            "duration_min": None,
            "intensity": "easy",
        },
    ]
    acts = [_act(1, "2026-11-30", "Ride", 50_000.0, 500.0, 7200)]
    res = build_race_build(acts, plan, "cycling", UnitSystem.IMPERIAL, TODAY, COVERED)
    by_start = {w.week_start: w for w in res.weeks}

    # Unsynced week after Dec 12 and before Dec 24 -> actual_hours is None, status is not_synced
    assert by_start["2026-12-14"].status == "not_synced"
    assert by_start["2026-12-14"].actual_hours is None

    # Planned-only week of Jan 11: 90m (1.5h) + 240m (4.0h) = 5.5h planned, actual is None
    assert by_start["2027-01-11"].status == "future"
    assert by_start["2027-01-11"].actual_hours is None
    assert by_start["2027-01-11"].planned_hours == pytest.approx(5.5)

    # Week with nothing planned -> planned_hours is None (never 0)
    assert by_start["2027-02-01"].planned_hours is None

    # Biggest still planned picks Jan 17
    assert res.demand.biggest_planned is not None
    assert res.demand.biggest_planned.entry_id == 90

    # Entries without duration are counted and named
    unscored_ids = {u.entry_id for u in res.unscored_planned}
    assert 92 in unscored_ids
    assert 89 in unscored_ids  # race with no goal_time_s
    assert res.selected_baseline is None
    assert res.comparison is None


def test_today_logged_workout_is_not_double_counted_with_today_planned_workout():
    # When synced today (covered_through == today), a 2h ride logged today satisfies a 2h planned
    # ride today so planned_hours for that week only counts truly remaining duration.
    plan = [
        _race(89, "2027-03-13", "Midsouth", sport="ride", dist_km=170.0, elev_m=2000.0),
        {
            "id": 90,
            "date": TODAY.isoformat(),
            "kind": "workout",
            "workout_type": "Long Ride",
            "duration_min": 120,
            "intensity": "moderate",
        },
        {
            "id": 91,
            "date": "2026-12-26",  # Saturday of same week (Mon Dec 21 - Sun Dec 27)
            "kind": "workout",
            "workout_type": "Easy Ride",
            "duration_min": 60,
            "intensity": "easy",
        },
    ]
    acts = [_act(1, TODAY.isoformat(), "Ride", 40_000.0, 500.0, 7200)]  # 2.0h done today
    res = build_race_build(acts, plan, "cycling", UnitSystem.IMPERIAL, TODAY, TODAY)
    this_wk = next(w for w in res.weeks if w.week_start == "2026-12-21")
    assert this_wk.actual_hours == pytest.approx(2.0)
    assert this_wk.planned_hours == pytest.approx(1.0)  # only Saturday's 1h, not today's 2h again
