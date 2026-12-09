"""Tests for local compressed Strava stream persistence and everything it unlocks:
offline reanalysis, zero-API-call deep dives, downsampled chart streams, and pace PRs.
"""

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from strides_ai import analysis, db, sync
from strides_ai.api.routers import activities as activities_router
from strides_ai.api.routers import progress as progress_router
from strides_ai.api.routers import sync as sync_router
from strides_ai.db.engine import get_engine
from strides_ai.progress import build_records
from strides_ai.sources import strava_source
from strides_ai.streams import (
    compress_streams,
    compute_best_efforts,
    decompress_streams,
    downsample_streams,
)
from strides_ai.units import UnitSystem


def _make_run_streams(
    duration_s: int = 1500,
    speed_m_s: float = 4.0,
    hr: int = 150,
    fast_final_km_speed: float | None = None,
) -> dict[str, list]:
    """Synthetic 1 Hz running streams with optional fast kick at the end."""
    times = list(range(duration_s + 1))
    dists = [0.0]
    vels = [speed_m_s]
    hrs = [hr]
    alts = [100.0]
    cads = [88]  # Strava half-cadence -> 176 spm

    dist = 0.0
    for t in range(1, duration_s + 1):
        v = speed_m_s
        if fast_final_km_speed is not None and t > duration_s - 250:
            v = fast_final_km_speed
        dist += v
        dists.append(round(dist, 2))
        vels.append(v)
        hrs.append(hr)
        alts.append(round(100.0 + 0.02 * t, 1))
        cads.append(88)

    return {
        "time": times,
        "distance": dists,
        "velocity_smooth": vels,
        "heartrate": hrs,
        "altitude": alts,
        "cadence": cads,
    }


def _insert_run(activity_id: int, day: str, distance_m: float = 6000.0, sport: str = "Run") -> dict:
    payload = {
        "id": activity_id,
        "name": f"Session {activity_id}",
        "start_date_local": f"{day}T07:00:00Z",
        "distance": distance_m,
        "moving_time": 1500,
        "elapsed_time": 1520,
        "total_elevation_gain": 30.0,
        "average_heartrate": 150.0,
        "max_heartrate": 172,
        "sport_type": sport,
    }
    db.upsert_activity(payload)
    return db.get_activity(activity_id)


# ── Pure stream helpers ───────────────────────────────────────────────────────


def test_compress_decompress_roundtrip_and_shrinks():
    streams = _make_run_streams(duration_s=1800)
    blob = compress_streams(streams)
    assert isinstance(blob, bytes)
    assert len(blob) < 15_000  # 1800s x 6 channels compresses tightly
    assert decompress_streams(blob) == streams


def test_compute_best_efforts_finds_fastest_segment_inside_run():
    # 1500s at 4.0 m/s (250s/km) except last 250s at 5.0 m/s (200s/km -> covers 1250 m)
    streams = _make_run_streams(duration_s=1500, speed_m_s=4.0, fast_final_km_speed=5.0)
    efforts = compute_best_efforts(streams)

    assert efforts["1k"] == pytest.approx(200.0, abs=0.5)
    assert "1mi" in efforts
    assert "5k" in efforts
    assert efforts["5k"] < 1250.0  # faster than steady 4.0 m/s because of the 5.0 m/s finish
    assert "10k" not in efforts  # total distance ~6250 m


def test_compute_best_efforts_rejects_gps_teleport():
    streams = {
        "time": [0, 1, 2, 3, 4],
        "distance": [0.0, 4.0, 1200.0, 1204.0, 1208.0],  # +1196 m in 1 second
    }
    assert compute_best_efforts(streams) == {}


def test_downsample_streams_caps_points_and_doubles_run_cadence():
    streams = _make_run_streams(duration_s=1200, speed_m_s=4.0, hr=155)
    run_out = downsample_streams(streams, is_run=True, max_points=100)
    assert run_out["sample_count"] == 1201
    assert len(run_out["points"]) <= 100
    assert run_out["channels"] == ["pace", "hr", "altitude", "cadence"]
    assert run_out["points"][0]["cadence"] == 176
    assert run_out["points"][0]["pace_s_per_km"] == pytest.approx(250.0, abs=1.0)

    ride_streams = {**streams, "watts": [220] * len(streams["time"])}
    ride_out = downsample_streams(ride_streams, is_run=False, max_points=80)
    assert len(ride_out["points"]) <= 80
    assert ride_out["channels"] == ["speed", "hr", "watts", "altitude", "cadence"]
    assert ride_out["points"][0]["cadence"] == 88
    assert ride_out["points"][0]["watts"] == 220


# ── DB persistence & cascade ──────────────────────────────────────────────────


def test_db_streams_upsert_get_and_cascade_delete(tmp_db):
    _insert_run(101, "2026-10-01")
    streams = _make_run_streams(duration_s=600, speed_m_s=4.0)

    db.save_activity_streams(101, streams)
    assert db.get_activity_streams(101) == streams
    assert 101 in db.get_cached_stream_ids()

    efforts = db.get_all_best_efforts()
    assert 101 in efforts
    assert efforts[101]["1k"] == pytest.approx(250.0, abs=0.5)

    # Empty dict is a no-op
    _insert_run(102, "2026-10-02")
    db.save_activity_streams(102, {})
    assert db.get_activity_streams(102) is None

    # Deleting parent activity cascades to activity_streams
    with get_engine().begin() as conn:
        conn.execute(sa.text("DELETE FROM activities WHERE id = 101"))
    assert db.get_activity_streams(101) is None


# ── Offline reanalysis ────────────────────────────────────────────────────────


def test_reanalyze_uses_cached_streams_without_hitting_strava(tmp_db, monkeypatch):
    act = _insert_run(201, "2026-10-05")
    streams = _make_run_streams(duration_s=600, speed_m_s=4.0, hr=145)

    # First analysis via _process_streams caches streams and computes Z2/Z3 at max_hr=200 (145/200=72.5% -> Z3)
    assert analysis._process_streams(act, streams, max_hr=200) == "done"
    assert db.get_activity_streams(201) is not None
    assert db.get_activity(201)["hr_zone_3_pct"] == pytest.approx(100.0)
    assert db.get_activity(201)["hr_zone_4_pct"] == pytest.approx(0.0)

    # Athlete lowers max_hr to 170 (145/170 = 85.3% -> Z4) and triggers Reanalyse all.
    # Neither Strava token lookup nor stream fetch should be called!
    monkeypatch.setattr(db, "get_max_hr", lambda: 170)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Strava should not be called when streams are cached")

    monkeypatch.setattr(analysis, "fetch_activity_streams", fail_if_called)
    monkeypatch.setattr("strides_ai.sources.strava.get_access_token", fail_if_called)

    app = FastAPI()
    app.include_router(sync_router.router, prefix="/api")
    resp = TestClient(app).post("/api/strava/reanalyze?restart=true")

    assert resp.status_code == 200
    assert resp.json() == {"queued": 1, "analyzed": 1, "remaining": 0, "rate_limited": False}
    updated = db.get_activity(201)
    assert updated["hr_zone_4_pct"] == pytest.approx(100.0)
    assert updated["hr_zone_3_pct"] == pytest.approx(0.0)


# ── Zero-API-call Deep Dive ───────────────────────────────────────────────────


def test_deep_dive_reads_cached_streams_and_caches_on_miss(tmp_db, monkeypatch):
    _insert_run(301, "2026-10-10")
    streams = _make_run_streams(duration_s=400, speed_m_s=3.5, hr=148)
    backend = MagicMock(prefers_precomputed_brief=False)

    with db._session() as s:
        activity_obj = s.get(db.Activity, 301)

    # First call: cache miss -> fetches once from Strava and stores locally
    fetch_calls = []

    def fake_fetch(activity_id, token):
        fetch_calls.append(activity_id)
        return streams

    monkeypatch.setattr("strides_ai.sources.strava.fetch_activity_streams", fake_fetch)
    monkeypatch.setattr(
        "strides_ai.sources.strava.get_settings",
        lambda: MagicMock(strava_client_id="id", strava_client_secret="secret"),
    )
    monkeypatch.setattr("strides_ai.sources.strava.get_access_token", lambda *a: "tok")

    sys_prompt, user_content = strava_source.build_deep_dive_content(
        activity_obj, backend, UnitSystem.METRIC
    )
    assert len(fetch_calls) == 1
    assert "ELAPSED" in user_content
    assert db.get_activity_streams(301) == streams

    # Second call: cache hit -> zero Strava calls even if token/fetch raise
    def fail(*args, **kwargs):
        raise AssertionError("Should not touch Strava on cached deep dive")

    monkeypatch.setattr("strides_ai.sources.strava.fetch_activity_streams", fail)
    monkeypatch.setattr("strides_ai.sources.strava.get_access_token", fail)

    sys_prompt2, user_content2 = strava_source.build_deep_dive_content(
        activity_obj, backend, UnitSystem.METRIC
    )
    assert sys_prompt2 == sys_prompt
    assert user_content2 == user_content


# ── GET /api/activities/{id}/streams ──────────────────────────────────────────


def test_activity_streams_endpoint_cache_hit_miss_and_on_demand_fetch(tmp_db, monkeypatch):
    _insert_run(401, "2026-10-12")
    streams = _make_run_streams(duration_s=600, speed_m_s=4.0, hr=152)

    app = FastAPI()
    app.include_router(activities_router.router, prefix="/api")
    client = TestClient(app)

    # 404 for missing activity
    assert client.get("/api/activities/99999/streams").status_code == 404

    # Cache miss with fetch=false does not touch Strava
    def fail(*args, **kwargs):
        raise AssertionError("fetch=false must not call Strava")

    monkeypatch.setattr(strava_source, "fetch_and_cache_streams", fail)
    miss = client.get("/api/activities/401/streams")
    assert miss.status_code == 200
    assert miss.json()["available"] is False
    assert miss.json()["cached"] is False

    # On-demand fetch=true populates cache and returns downsampled points
    def fake_fetch_and_cache(activity_id):
        db.save_activity_streams(activity_id, streams)
        return streams

    monkeypatch.setattr(strava_source, "fetch_and_cache_streams", fake_fetch_and_cache)
    fetched = client.get("/api/activities/401/streams?fetch=true&max_points=60")
    assert fetched.status_code == 200
    body = fetched.json()
    assert body["available"] is True
    assert body["cached"] is True
    assert body["is_run"] is True
    assert len(body["points"]) <= 60
    assert "pace" in body["channels"]
    assert "hr" in body["channels"]

    # Subsequent fetch=false is now an instant cache hit
    monkeypatch.setattr(strava_source, "fetch_and_cache_streams", fail)
    hit = client.get("/api/activities/401/streams?max_points=50")
    assert hit.status_code == 200
    assert hit.json()["available"] is True
    assert len(hit.json()["points"]) <= 50


# ── Local pace PRs in progress.py ─────────────────────────────────────────────


def test_progress_includes_run_pace_prs_from_cached_streams(tmp_db):
    today = date(2026, 11, 20)
    rows = []
    best_efforts = {}

    # 6 runs spanning 35 days so run records are eligible
    for idx in range(6):
        day = (today - timedelta(days=35 - idx * 6)).isoformat()
        act_id = 500 + idx
        rows.append(
            {
                "id": act_id,
                "date": day,
                "sport_type": "Run",
                "distance_m": 6000.0,
                "elevation_gain_m": 40.0,
            }
        )
        # Run 504 (most recent-ish) is fastest 1K (210s) and 5K (1140s); earlier run 501 had 230s / 1200s
        if idx == 1:
            best_efforts[act_id] = {"1k": 230.0, "5k": 1200.0}
        elif idx == 4:
            best_efforts[act_id] = {"1k": 210.0, "5k": 1140.0}

    # Add a fast cycling ride whose stream best efforts must NEVER leak into run PRs
    rows.append(
        {
            "id": 600,
            "date": (today - timedelta(days=2)).isoformat(),
            "sport_type": "Ride",
            "distance_m": 30000.0,
            "elevation_gain_m": 200.0,
        }
    )
    best_efforts[600] = {"1k": 100.0, "5k": 500.0}

    records = {r.id: r for r in build_records(rows, UnitSystem.METRIC, today, best_efforts)}
    assert "run.best_1k" in records
    assert "run.best_5k" in records
    assert records["run.best_1k"].activity_id == 504
    assert records["run.best_1k"].value == 210.0
    assert records["run.best_1k"].formatted == "3:30 (3:30/km)"
    assert records["run.best_1k"].previous is not None
    assert records["run.best_1k"].previous.value == 230.0
    assert records["run.best_5k"].formatted == "19:00 (3:48/km)"

    # Imperial formatting converts pace to /mi while keeping clock time
    imp_records = {r.id: r for r in build_records(rows, UnitSystem.IMPERIAL, today, best_efforts)}
    assert imp_records["run.best_5k"].formatted.startswith("19:00 (")
    assert "/mi)" in imp_records["run.best_5k"].formatted


def test_progress_router_wires_cached_best_efforts(tmp_db):
    today = date.today()
    for idx in range(6):
        day = (today - timedelta(days=35 - idx * 6)).isoformat()
        _insert_run(700 + idx, day, distance_m=6000.0)

    # Save streams for two runs so best efforts are stored on activity_streams
    db.save_activity_streams(701, _make_run_streams(duration_s=1500, speed_m_s=4.0))
    db.save_activity_streams(
        705, _make_run_streams(duration_s=1500, speed_m_s=4.0, fast_final_km_speed=5.0)
    )

    app = FastAPI()
    app.include_router(progress_router.router, prefix="/api")
    resp = TestClient(app).get("/api/progress")
    assert resp.status_code == 200
    rec_by_id = {r["id"]: r for r in resp.json()["records"]}
    assert "run.best_1k" in rec_by_id
    assert rec_by_id["run.best_1k"]["activity_id"] == 705
    assert rec_by_id["run.best_1k"]["value"] == pytest.approx(200.0, abs=0.5)


# ── Edge-case regression tests ────────────────────────────────────────────────


def test_duplicate_timestamp_lap_marker_does_not_drop_best_efforts():
    # Two samples sharing t=100 (e.g. watch lap marker) with a 2 m delta must not abort PRs
    times = list(range(0, 301))
    dists = [t * 4.0 for t in times]
    times.insert(101, 100)
    dists.insert(101, 402.0)
    efforts = compute_best_efforts({"time": times, "distance": dists})
    assert efforts["1k"] == pytest.approx(250.0, abs=1.0)


def test_empty_list_streams_are_not_cached(tmp_db):
    _insert_run(801, "2026-10-15")
    db.save_activity_streams(801, {"time": [], "heartrate": []})
    assert db.get_activity_streams(801) is None


def test_hevy_null_status_does_not_break_offline_reanalyze(tmp_db, monkeypatch):
    act = _insert_run(802, "2026-10-16")
    streams = _make_run_streams(duration_s=400, speed_m_s=4.0, hr=150)
    assert analysis._process_streams(act, streams, max_hr=190) == "done"

    # Insert a HEVY workout with NULL analysis_status
    db.upsert_hevy_workout(
        {
            "id": -9999,
            "name": "Strength",
            "date": "2026-10-16",
            "moving_time_s": 2400,
            "elapsed_time_s": 2400,
            "external_id": "hevy-1",
            "exercises_json": "[]",
            "total_volume_kg": 1000.0,
            "total_sets": 10,
            "raw_json": "{}",
        }
    )

    def fail(*args, **kwargs):
        raise AssertionError("Offline reanalyze must ignore HEVY rows and never call Strava")

    monkeypatch.setattr("strides_ai.sources.strava.get_access_token", fail)
    monkeypatch.setattr(analysis, "fetch_activity_streams", fail)

    result = strava_source.reanalyze(restart=True)
    assert result == {"queued": 1, "analyzed": 1, "remaining": 0, "rate_limited": False}


def test_on_demand_fetch_404_marks_skipped(tmp_db, monkeypatch):
    _insert_run(803, "2026-10-17")
    monkeypatch.setattr(strava_source, "fetch_and_cache_streams", lambda _id: {})

    app = FastAPI()
    app.include_router(activities_router.router, prefix="/api")
    resp = TestClient(app).get("/api/activities/803/streams?fetch=true")
    assert resp.status_code == 200
    assert resp.json()["available"] is False
    assert resp.json()["no_streams"] is True
    assert db.get_activity(803)["analysis_status"] == "skipped"


def test_effort_time_and_pace_rounding_agree():
    from strides_ai.progress import _format_effort_time

    # 359.8s for 1 mile rounds to 6:00 and should display 6:00/mi, not 5:59/mi
    assert _format_effort_time(359.8, 1609.344, UnitSystem.IMPERIAL) == "6:00 (6:00/mi)"
