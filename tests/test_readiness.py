"""Tests for subjective daily readiness, post-workout RPE, API routes, and coach integration."""

from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import Session

from strides_ai.activity_context import build_activity_card
from strides_ai.analysis import build_precomputed_brief, condense_streams_for_deep_dive
from strides_ai.api.routers.readiness import (
    ReadinessBody,
    delete_readiness_day,
    get_readiness_day,
    list_readiness,
    put_readiness_day,
)
from strides_ai.coach import build_system
from strides_ai.db.engine import get_engine
from strides_ai.modes import _running_log_row
from strides_ai.readiness import (
    compute_baselines,
    compute_readiness_alerts,
    format_rpe,
    render_day_readiness,
    render_readiness_for_prompt,
    rpe_short,
)

TODAY = date(2026, 12, 8)


def _session():
    return Session(get_engine())


# ── Pure readiness & RPE helpers ──────────────────────────────────────────────


def test_rpe_formatting():
    assert rpe_short(None) == "—"
    assert rpe_short(7.0) == "7"
    assert rpe_short(7.5) == "7.5"
    assert rpe_short(10.0) == "10"
    assert format_rpe(None) is None
    assert format_rpe(8.0) == "8/10 (Very hard)"
    assert format_rpe(6.5) == "6.5/10 (Somewhat hard)"


def test_baselines_require_minimum_samples_and_use_28d_window():
    entries = [
        {
            "date": (TODAY - timedelta(days=i)).isoformat(),
            "resting_hr": 48 + (i % 3),
            "hrv_ms": 60.0,
        }
        for i in range(4)
    ]
    base = compute_baselines(entries, TODAY)
    assert base["resting_hr_median"] is None
    assert base["resting_hr_count"] == 4
    assert base["hrv_ms_median"] is None

    # Add a 5th sample inside the window and an outlier outside the 28-day window.
    entries.append(
        {"date": (TODAY - timedelta(days=10)).isoformat(), "resting_hr": 50, "hrv_ms": 58.0}
    )
    entries.append(
        {"date": (TODAY - timedelta(days=40)).isoformat(), "resting_hr": 99, "hrv_ms": 10.0}
    )
    base = compute_baselines(entries, TODAY)
    assert base["resting_hr_count"] == 5
    assert base["resting_hr_median"] == 49.0
    assert base["hrv_ms_median"] == 60.0


def test_readiness_alerts_flag_illness_niggle_autonomic_and_subjective_signals():
    history = [
        {"date": (TODAY - timedelta(days=i)).isoformat(), "resting_hr": 48, "hrv_ms": 60.0}
        for i in range(1, 8)
    ]
    history.append(
        {
            "date": TODAY.isoformat(),
            "sleep_quality": 2,
            "soreness": 4,
            "resting_hr": 54,  # +6 vs median 48
            "hrv_ms": 48.0,  # -20% vs median 60
            "niggle": True,
            "illness": True,
            "notes": "scratchy throat, tight calf",
        }
    )
    alerts = compute_readiness_alerts(history, TODAY)
    kinds = {a["kind"] for a in alerts}
    assert kinds == {
        "illness",
        "niggle",
        "elevated_rhr",
        "depressed_hrv",
        "poor_sleep",
        "high_soreness",
    }


def test_render_readiness_for_prompt_empty_when_no_recent_entries():
    old = [{"date": (TODAY - timedelta(days=30)).isoformat(), "sleep_quality": 4}]
    assert render_readiness_for_prompt(old, TODAY) == ""
    assert render_readiness_for_prompt([], TODAY) == ""


def test_render_readiness_for_prompt_includes_baselines_alerts_and_table():
    entries = [
        {
            "date": (TODAY - timedelta(days=i)).isoformat(),
            "resting_hr": 50,
            "hrv_ms": 60.0,
            "sleep_quality": 4,
        }
        for i in range(1, 7)
    ]
    entries.append(
        {
            "date": TODAY.isoformat(),
            "sleep_quality": 2,
            "soreness": 4,
            "resting_hr": 56,
            "hrv_ms": 45.0,
            "niggle": True,
            "illness": False,
            "notes": "Hot and humid, left hamstring tight",
        }
    )
    text = render_readiness_for_prompt(entries, TODAY)
    assert "## Daily Readiness & Subjective Check-ins (last 14 days)" in text
    assert "28-day baselines: resting HR 50 bpm" in text
    assert "Niggle flagged on Tue 2026-12-08" in text
    assert "2/5 Fair" in text
    assert "4/5 Heavy" in text
    assert "Hot and humid, left hamstring tight" in text


def test_render_day_readiness_includes_deltas_and_flags():
    entry = {
        "date": TODAY.isoformat(),
        "sleep_quality": 2,
        "soreness": 4,
        "resting_hr": 55,
        "hrv_ms": 42.0,
        "niggle": True,
        "illness": False,
        "notes": "poor sleep",
    }
    baselines = {"resting_hr_median": 48.0, "hrv_ms_median": 60.0}
    line = render_day_readiness(entry, baselines)
    assert "Tue 2026-12-08" in line
    assert "sleep 2/5 (Fair)" in line
    assert "legs 4/5 (Heavy)" in line
    assert "+7 vs 28d median 48" in line
    assert "-30% vs 28d median 60" in line
    assert "flags: niggle" in line
    assert '"poor sleep"' in line


# ── Readiness API & DB CRUD ───────────────────────────────────────────────────


def test_readiness_router_crud_and_validation(tmp_db):
    day = "2026-12-08"
    with _session() as s:
        assert get_readiness_day(day, session=s)["entry"] is None

        saved = put_readiness_day(
            day,
            ReadinessBody(
                sleep_quality=4,
                soreness=2,
                resting_hr=49,
                hrv_ms=62.5,
                niggle=True,
                illness=False,
                notes="  slight calf tightness  ",
            ),
            session=s,
        )
        assert saved["entry"]["date"] == day
        assert saved["entry"]["sleep_quality"] == 4
        assert saved["entry"]["niggle"] is True
        assert saved["entry"]["notes"] == "slight calf tightness"

        # Update existing day
        updated = put_readiness_day(
            day,
            ReadinessBody(sleep_quality=5, soreness=1, niggle=False, illness=False),
            session=s,
        )
        assert updated["entry"]["sleep_quality"] == 5
        assert updated["entry"]["niggle"] is False
        assert updated["entry"]["resting_hr"] is None

        listed = list_readiness(start_date="2026-12-01", end_date="2026-12-10", session=s)
        assert len(listed["entries"]) == 1

        delete_readiness_day(day, session=s)
        assert get_readiness_day(day, session=s)["entry"] is None

        with pytest.raises(HTTPException) as exc:
            delete_readiness_day(day, session=s)
        assert exc.value.status_code == 404

        with pytest.raises(HTTPException) as bad_date:
            get_readiness_day("not-a-date", session=s)
        assert bad_date.value.status_code == 400

        with pytest.raises(HTTPException) as bad_range:
            list_readiness(start_date="2026-12-10", end_date="2026-12-01", session=s)
        assert bad_range.value.status_code == 400


def test_readiness_body_rejects_out_of_range_values():
    with pytest.raises(ValidationError):
        ReadinessBody()
    with pytest.raises(ValidationError):
        ReadinessBody(notes="   ")
    with pytest.raises(ValidationError):
        ReadinessBody(sleep_quality=6)
    with pytest.raises(ValidationError):
        ReadinessBody(soreness=0)
    with pytest.raises(ValidationError):
        ReadinessBody(resting_hr=200)
    with pytest.raises(ValidationError):
        ReadinessBody(hrv_ms=0)


def test_rhr_half_median_arithmetic_and_utc_plus_one_day_visibility():
    # Even-count median 49.5 rounds to 50; 55 bpm must show +5 vs 50 (not +6 vs 50).
    line = render_day_readiness(
        {"date": TODAY.isoformat(), "resting_hr": 55},
        baselines={"resting_hr_median": 49.5},
    )
    assert "+5 vs 28d median 50" in line

    # A UTC+ athlete logging a morning check-in for server_today + 1 is still surfaced.
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    entries = [{"date": tomorrow, "sleep_quality": 2, "illness": True, "niggle": False}]
    prompt = render_readiness_for_prompt(entries, TODAY)
    assert "Illness flagged" in prompt
    assert tomorrow in prompt


# ── Coach, Activity Card, Deep Dive, and Log integration ──────────────────────


def test_activity_card_and_deep_dive_include_rpe_and_readiness():
    act = {
        "name": "Threshold Run",
        "date": "2026-12-08",
        "sport_type": "Run",
        "distance_m": 10_000.0,
        "moving_time_s": 2_700,
        "avg_pace_s_per_km": 270.0,
        "avg_hr": 168.0,
        "max_hr": 180,
        "elevation_gain_m": 40.0,
        "perceived_exertion": 8.0,
        "user_notes": "Hot afternoon",
    }
    readiness = {
        "date": "2026-12-08",
        "sleep_quality": 2,
        "soreness": 4,
        "niggle": False,
        "illness": False,
    }
    card = build_activity_card(act, readiness=readiness)
    assert "RPE: 8/10" in card
    assert "Daily readiness (Tue 2026-12-08): sleep 2/5 (Fair), legs 4/5 (Heavy)" in card

    streams = {
        "time": [0, 60, 120],
        "heartrate": [140, 155, 165],
        "velocity_smooth": [3.5, 3.6, 3.5],
        "cadence": [85, 86, 85],
        "altitude": [100, 102, 101],
    }
    dd = condense_streams_for_deep_dive(streams, act)
    assert "Perceived exertion (RPE): 8/10" in dd
    brief = build_precomputed_brief(streams, act)
    assert "Perceived exertion (RPE): 8/10" in brief


def test_build_system_includes_readiness_when_present_and_omits_when_empty(tmp_db):
    empty_prompt = build_system("Profile", [], mode="running", activities=[], readiness=[])
    readiness_part = next(p for p in empty_prompt.required if p.key == "readiness")
    assert readiness_part.text == ""

    today_iso = date.today().isoformat()
    populated = build_system(
        "Profile",
        [],
        mode="running",
        activities=[],
        readiness=[
            {"date": today_iso, "sleep_quality": 2, "soreness": 4, "illness": True, "niggle": False}
        ],
    )
    readiness_part = next(p for p in populated.required if p.key == "readiness")
    assert "## Daily Readiness & Subjective Check-ins" in readiness_part.text
    assert "Illness flagged" in readiness_part.text


def test_training_log_formats_rpe_cleanly():
    row = {
        "date": "2026-12-08",
        "name": "Intervals",
        "distance_m": 10000.0,
        "moving_time_s": 2700,
        "avg_pace_s_per_km": 270.0,
        "avg_hr": 165,
        "max_hr": 182,
        "avg_cadence": 176,
        "elevation_gain_m": 40.0,
        "suffer_score": 80,
        "perceived_exertion": 8.0,
        "climb_m_per_km": 4.0,
        "pace_fade_s_per_km": 2.0,
        "cardiac_decoupling_pct": 2.1,
        "hr_zone_1_pct": 10.0,
        "hr_zone_2_pct": 30.0,
        "hr_zone_3_pct": 20.0,
        "hr_zone_4_pct": 30.0,
        "hr_zone_5_pct": 10.0,
        "effort_efficiency_score": 70.0,
        "suffer_score_mismatch_flag": 0,
        "sport_type": "Run",
    }
    line = _running_log_row(row)
    assert "|   8 |" in line
