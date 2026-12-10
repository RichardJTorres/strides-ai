import json
from datetime import date

import pytest

from strides_ai.analytics.intensity import weekly_intensity
from strides_ai.training_state import build_training_state, render_for_prompt
from strides_ai.units import UnitSystem

TODAY = date(2026, 12, 8)


def activity(zone=None, **kwargs):
    row = {"date": "2026-12-07", "sport_type": "Run", "moving_time_s": 3600}
    if zone:
        row.update({f"hr_zone_{i}_pct": 100 if i == zone else 0 for i in range(1, 6)})
    return {**row, **kwargs}


def test_equal_volume_different_stress():
    easy = weekly_intensity([activity(1)], TODAY)["weeks"][0]
    hard = weekly_intensity([activity(5)], TODAY)["weeks"][0]
    assert easy["minutes"] == hard["minutes"] == 60
    assert easy["stress"]["zone_trimp"] == 60
    assert hard["stress"]["zone_trimp"] == 300


def test_precedence_raw_payload_and_no_mixing():
    rows = [
        activity(5, raw_json=json.dumps({"tss": 90, "hrTSS": 80})),
        activity(5, hrtss=70),
        activity(5, trimp=150),
        activity(perceived_exertion=7),
        activity(),
    ]
    week = weekly_intensity(rows, TODAY)["weeks"][0]
    assert week["stress"] == {"tss": 90, "hrtss": 70, "trimp": 150, "zone_trimp": None, "srpe": 420}
    assert week["stress_coverage_pct"] == 80
    assert week["zone_coverage_pct"] == 60


def test_duration_weighted_distribution_and_unknown():
    week = weekly_intensity([activity(2, moving_time_s=14400), activity(5), activity()], TODAY)[
        "weeks"
    ][0]
    assert week["low_pct"] == 80
    assert week["high_pct"] == 20
    assert week["moderate_pct"] == 0
    assert week["unknown_minutes"] == 60
    assert week["zone_coverage_pct"] == pytest.approx(100 * 5 / 6)


@pytest.mark.parametrize("value", [True, -1, float("nan"), float("inf"), "90"])
def test_invalid_scores_fall_back(value):
    week = weekly_intensity([activity(tss=value, perceived_exertion=3)], TODAY)["weeks"][0]
    assert week["stress"]["srpe"] == 180
    assert week["stress"]["tss"] is None


def test_partial_zones_missing_and_zero_score():
    week = weekly_intensity([activity(hr_zone_1_pct=100, tss=0)], TODAY)["weeks"][0]
    assert week["low_pct"] is None
    assert week["unknown_minutes"] == 60
    assert week["stress"]["tss"] == 0
    assert week["stress_coverage_pct"] == 100


def test_dates_rest_weeks_and_bad_duration():
    result = weekly_intensity(
        [
            activity(date="bad"),
            activity(date="2027-01-01"),
            activity(moving_time_s=float("inf")),
            activity(date="2026-11-23"),
        ],
        TODAY,
    )
    assert len(result["weeks"]) == 3
    assert result["weeks"][1]["activities"] == 0
    assert result["weeks"][1]["low_pct"] is None
    assert result["weeks"][-1]["is_current"]
    assert weekly_intensity([], TODAY)["weeks"] == []


def test_state_preserves_volume_and_coach_sees_intensity():
    states = [
        build_training_state([activity(zone)], [], {}, "running", UnitSystem.METRIC, TODAY)
        for zone in (1, 5)
    ]
    assert states[0].load == states[1].load
    assert states[0].weeks == states[1].weeks
    assert states[0].to_dict()["intensity"]["weeks"][0]["stress"]["zone_trimp"] == 60
    assert "zone_trimp 300.0" in render_for_prompt(states[1])
