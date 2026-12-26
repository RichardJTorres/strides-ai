"""Tests for strides_ai.analytics.history."""

from datetime import date

import pytest

from strides_ai.analytics.history import build_history
from strides_ai.units import UnitSystem

TODAY = date(2026, 12, 24)
COVERED = date(2026, 12, 12)  # Saturday -> week of Dec 7 is partial; Dec 14 & Dec 21 are not_synced


def _act(
    i: int,
    d: str,
    sport: str = "Ride",
    moving_s: int = 3600,
    elev_m: float = 200.0,
    zones: tuple[float, float, float, float, float] | None = (20.0, 50.0, 20.0, 10.0, 0.0),
    max_hr: int | None = 172,
) -> dict:
    row = {
        "id": i,
        "date": d,
        "name": f"Act {i}",
        "sport_type": sport,
        "distance_m": 25_000.0,
        "moving_time_s": moving_s,
        "elapsed_time_s": moving_s + 60,
        "elevation_gain_m": elev_m,
        "max_hr": max_hr,
    }
    if zones is not None:
        for idx, val in enumerate(zones, start=1):
            row[f"hr_zone_{idx}_pct"] = val
    return row


def test_stale_sync_produces_null_not_zero_and_marks_partial_week():
    rows = [
        _act(1, "2026-11-10", moving_s=7200),  # week of Nov 9 (2.0 h)
        _act(2, "2026-12-08", moving_s=3600),  # week of Dec 7 (partial: 1.0 h)
    ]
    res = build_history(
        rows, "hybrid", UnitSystem.IMPERIAL, TODAY, COVERED, weeks=26, max_hr_setting=180
    )
    assert len(res.weeks) == 26
    by_wk = {w.week_start: w for w in res.weeks}

    # Week before first activity -> no_data, null
    assert by_wk["2026-11-02"].status == "no_data"
    assert by_wk["2026-11-02"].total_hours is None

    # Covered week with no activities -> 0.0
    assert by_wk["2026-11-16"].status == "covered"
    assert by_wk["2026-11-16"].total_hours == 0.0

    # Partial week containing Saturday Dec 12
    assert by_wk["2026-12-07"].status == "partial"
    assert by_wk["2026-12-07"].total_hours == 1.0
    assert by_wk["2026-12-07"].ctl_hours_per_week is not None

    # Unsynced weeks after Dec 12 -> null, NOT 0, and CTL is null
    assert by_wk["2026-12-14"].status == "not_synced"
    assert by_wk["2026-12-14"].total_hours is None
    assert by_wk["2026-12-14"].ctl_hours_per_week is None
    assert by_wk["2026-12-21"].status == "not_synced"
    assert by_wk["2026-12-21"].total_hours is None

    # Same week last year is None before first activity
    assert by_wk["2026-12-07"].last_year_hours is None

    # Max HR metadata reported
    assert res.max_hr_setting == 180
    assert res.highest_recorded_hr == 172


def test_no_hr_sessions_stay_separate_and_never_count_as_easy():
    rows = [
        _act(1, "2026-11-30", moving_s=3600, zones=(50.0, 50.0, 0.0, 0.0, 0.0)),  # 1h easy
        _act(2, "2026-12-01", moving_s=3600, zones=None),  # 1h no HR
        _act(
            3, "2026-12-02", sport="Unknown", moving_s=3600, zones=None
        ),  # walk excluded from hybrid cardio
    ]
    res = build_history(rows, "hybrid", UnitSystem.METRIC, TODAY, COVERED, weeks=26)
    wk = next(w for w in res.weeks if w.week_start == "2026-11-30")
    assert wk.total_hours == pytest.approx(2.0)
    assert wk.easy_hours == pytest.approx(1.0)
    assert wk.no_hr_hours == pytest.approx(1.0)
    assert res.intensity_12wk.easy_pct == 100
    assert res.intensity_12wk.no_hr_pct == 50


def test_52_weeks_and_last_year_comparison():
    rows = [
        _act(1, "2025-11-10", moving_s=7200, elev_m=500.0),
        _act(2, "2026-11-09", moving_s=10_800, elev_m=800.0),
    ]
    res = build_history(rows, "cycling", UnitSystem.METRIC, TODAY, COVERED, weeks=52)
    assert len(res.weeks) == 52
    wk = next(w for w in res.weeks if w.week_start == "2026-11-09")
    assert wk.total_hours == pytest.approx(3.0)
    assert wk.last_year_hours == pytest.approx(2.0)
    assert wk.last_year_climb_m == pytest.approx(500.0)
    assert res.ytd.ytd_hours == pytest.approx(3.0)
    assert res.ytd.last_year_ytd_hours == pytest.approx(2.0)
