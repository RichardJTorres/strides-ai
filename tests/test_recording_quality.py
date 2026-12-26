"""Tests for strides_ai.recording_quality and its integration across readers."""

from datetime import date

import pytest

from strides_ai.analytics.adapters import to_cardio_analytics
from strides_ai.analytics.intensity import weekly_intensity
from strides_ai.coach import older_activity_summary
from strides_ai.lookup_tools import search_activities, weekly_totals
from strides_ai.modes import MODES
from strides_ai.progress import monthly_progression
from strides_ai.recording_quality import duration_validity, gate_duration
from strides_ai.units import UnitSystem


def _ride(
    i: int,
    *,
    d: str = "2026-08-20",
    sport: str = "Ride",
    dist_m: float = 21_271.1,
    moving_s: int = 31_374,
    elapsed_s: int | None = 31_374,
    elev_m: float = 300.0,
) -> dict:
    return {
        "id": i,
        "date": d,
        "name": f"Ride {i}",
        "sport_type": sport,
        "source": "strava",
        "distance_m": dist_m,
        "elevation_gain_m": elev_m,
        "moving_time_s": moving_s,
        "elapsed_time_s": elapsed_s,
        "avg_pace_s_per_km": moving_s / (dist_m / 1000.0) if dist_m else None,
        "avg_hr": 110.0,
        "max_hr": 140,
        "avg_cadence": 70.0,
        "suffer_score": 45,
        "hr_zone_1_pct": 60.0,
        "hr_zone_2_pct": 30.0,
        "hr_zone_3_pct": 10.0,
        "hr_zone_4_pct": 0.0,
        "hr_zone_5_pct": 0.0,
    }


def test_four_portland_unpaused_rides_are_gated_and_preserve_distance_and_climb():
    portland = [
        _ride(1, d="2026-08-20", dist_m=21_271.1, moving_s=31_374, elapsed_s=31_374),
        _ride(2, d="2026-08-21", dist_m=7_404.8, moving_s=5_681, elapsed_s=5_681),
        _ride(3, d="2026-08-21", dist_m=17_646.2, moving_s=7_840, elapsed_s=7_840),
        _ride(4, d="2026-08-22", dist_m=6_508.8, moving_s=5_015, elapsed_s=5_015),
    ]
    for row in portland:
        ok, reason = duration_validity(row)
        assert ok is False and reason == "unpaused_ride"
        gated = gate_duration(row)
        assert gated is not row  # never mutates original
        assert row["moving_time_s"] is not None
        assert gated["moving_time_s"] is None
        assert gated["avg_pace_s_per_km"] is None
        assert gated["suffer_score"] is None
        assert all(gated[f"hr_zone_{z}_pct"] is None for z in range(1, 6))
        assert gated["duration_na_reason"] == "unpaused_ride"
        # Distance and elevation still count
        assert gated["distance_m"] == row["distance_m"]
        assert gated["elevation_gain_m"] == row["elevation_gain_m"]


def test_gravel_ride_also_gated():
    row = _ride(5, sport="GravelRide", dist_m=10_000.0, moving_s=5_000, elapsed_s=5_000)
    assert duration_validity(row) == (False, "unpaused_ride")


def test_slow_genuine_ride_with_pauses_is_not_gated():
    row = _ride(6, dist_m=10_000.0, moving_s=5_000, elapsed_s=5_200)
    assert duration_validity(row) == (True, None)
    assert gate_duration(row) is row


def test_virtual_ride_is_never_gated():
    row = _ride(7, sport="VirtualRide", dist_m=5_000.0, moving_s=5_000, elapsed_s=5_000)
    assert duration_validity(row) == (True, None)
    assert gate_duration(row) is row


def test_missing_elapsed_time_is_not_gated():
    row = _ride(8, dist_m=5_000.0, moving_s=5_000, elapsed_s=None)
    assert duration_validity(row) == (True, None)
    assert gate_duration(row) is row


def test_speed_at_or_above_threshold_is_not_gated():
    # Exactly 2.5 m/s -> valid
    row = _ride(9, dist_m=25_000.0, moving_s=10_000, elapsed_s=10_000)
    assert duration_validity(row) == (True, None)


def test_gate_applied_across_adapters_intensity_progress_lookup_modes_coach():
    bad = _ride(
        10, d="2026-08-20", dist_m=20_000.0, moving_s=30_000, elapsed_s=30_000, elev_m=400.0
    )
    good = _ride(11, d="2026-08-21", dist_m=30_000.0, moving_s=3_600, elapsed_s=3_700, elev_m=600.0)
    today = date(2026, 8, 25)

    # adapters.to_cardio_analytics
    acts = to_cardio_analytics([bad, good])
    assert acts[0].moving_time_s is None and acts[0].distance_m == 20_000.0
    assert acts[1].moving_time_s == 3_600

    # analytics.intensity.weekly_intensity
    inten = weekly_intensity([bad, good], today)
    aug17 = next(w for w in inten["weeks"] if w["week_start"] == "2026-08-17")
    assert aug17["minutes"] == pytest.approx(60.0)

    # progress.monthly_progression: distance & climb count, hours exclude bad recording
    prog = monthly_progression([bad, good], "ride", 1, today)
    m = prog.months[0]
    assert m.hours == pytest.approx(1.0)
    assert m.distance_m == pytest.approx(50_000.0)
    assert m.climb_m == pytest.approx(1_000.0)

    # lookup_tools.weekly_totals
    wt = weekly_totals([bad, good], {"weeks": 2, "sport": "ride"}, UnitSystem.METRIC, today)
    assert "  1.0 |" in wt  # 1.0 h, not 9.3 h

    # lookup_tools.search_activities(sort_by="duration"): good (1h) sorts before gated (None)
    res = search_activities(
        [bad, good], {"sort_by": "duration", "sport": "ride"}, UnitSystem.METRIC
    )
    assert res.index("Ride 11") < res.index("Ride 10")

    # modes.py log row masks duration/speed/suffer/zones
    line = MODES["cycling"].format_log_row(bad, UnitSystem.METRIC)
    assert "8h20m" not in line

    # coach.older_activity_summary
    summary = older_activity_summary([bad, good], today=date(2026, 9, 1), units=UnitSystem.METRIC)
    assert "minutes=60.0" in summary
    assert "km=50.00" in summary
