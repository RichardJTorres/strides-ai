"""Tests for strides_ai.analytics.coverage."""

from datetime import date

from strides_ai.analytics.coverage import build_coverage, compute_covered_through
from strides_ai.units import UnitSystem

TODAY = date(2026, 12, 24)


def test_covered_through_is_none_with_no_activities_and_no_sync():
    covered, payload = build_coverage([], [], None, TODAY, UnitSystem.IMPERIAL)
    assert covered is None
    assert payload.covered_through is None
    assert payload.is_stale is True


def test_covered_through_uses_later_of_sync_and_activity_capped_at_today():
    rows = [{"id": 1, "date": "2026-12-10", "sport_type": "Run"}]
    # Sync on Dec 12 > activity on Dec 10 -> Dec 12
    c = compute_covered_through(rows, "2026-12-12T20:00:00+00:00", TODAY)
    assert c == date(2026, 12, 12)

    # Activity on Dec 15 > sync on Dec 12 -> Dec 15
    rows2 = [{"id": 1, "date": "2026-12-15", "sport_type": "Run"}]
    c2 = compute_covered_through(rows2, "2026-12-12T20:00:00+00:00", TODAY)
    assert c2 == date(2026, 12, 15)

    # Future activity capped at today
    rows3 = [{"id": 1, "date": "2026-12-30", "sport_type": "Run"}]
    c3 = compute_covered_through(rows3, None, TODAY)
    assert c3 == TODAY


def test_coverage_lists_excluded_recordings_and_stale_flag():
    bad_ride = {
        "id": 99,
        "date": "2026-08-20",
        "name": "Mystery ride",
        "sport_type": "Ride",
        "distance_m": 21_271.1,
        "moving_time_s": 31_374,
        "elapsed_time_s": 31_374,
    }
    good_run = {
        "id": 100,
        "date": "2026-12-12",
        "name": "Run",
        "sport_type": "Run",
        "moving_time_s": 1800,
    }

    covered, payload = build_coverage(
        [bad_ride, good_run],
        [bad_ride, good_run],
        "2026-12-12T20:00:00+00:00",
        TODAY,
        UnitSystem.IMPERIAL,
    )
    assert covered == date(2026, 12, 12)
    assert payload.is_stale is True
    assert payload.covered_through_label == "Sat Dec 12"
    assert len(payload.excluded_recordings) == 1
    assert payload.excluded_recordings[0].activity_id == 99
    assert payload.excluded_hours == 8.7

    # When synced today, not stale
    _, fresh = build_coverage(
        [good_run], [good_run], "2026-12-24T20:00:00+00:00", TODAY, UnitSystem.METRIC
    )
    assert fresh.is_stale is False
