"""Tests for PATCH /api/activities/{id}/notes (notes + RPE), sync preservation, and deep-dive RPE."""

import asyncio
import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import Session

from strides_ai import db
from strides_ai.analysis import build_precomputed_brief, condense_streams_for_deep_dive
from strides_ai.api.routers.analysis import NotesRequest, save_notes
from strides_ai.db import activities as crud
from strides_ai.db.engine import get_engine


def _patch(activity_id: int, payload: dict) -> None:
    body = NotesRequest.model_validate(payload)
    with Session(get_engine()) as session:
        asyncio.run(save_notes(activity_id=activity_id, body=body, session=session))


def _get(activity_id: int):
    with Session(get_engine()) as session:
        return crud.get(session, activity_id)


def test_notes_only_preserves_existing_rpe(tmp_db, sample_activity):
    db.upsert_activity(sample_activity)
    assert _get(1001).perceived_exertion == 5.0

    _patch(1001, {"notes": "Felt strong in the wind"})

    row = _get(1001)
    assert row.user_notes == "Felt strong in the wind"
    assert row.perceived_exertion == 5.0


def test_rpe_only_preserves_existing_notes(tmp_db, sample_activity):
    db.upsert_activity(sample_activity)
    _patch(1001, {"notes": "Easy morning loop"})
    _patch(1001, {"perceived_exertion": 7.5})

    row = _get(1001)
    assert row.user_notes == "Easy morning loop"
    assert row.perceived_exertion == 7.5


def test_notes_and_rpe_saved_and_rpe_can_be_cleared_with_null(tmp_db, sample_activity):
    db.upsert_activity(sample_activity)
    _patch(1001, {"notes": "Hard tempo", "perceived_exertion": 8})

    row = _get(1001)
    assert row.user_notes == "Hard tempo"
    assert row.perceived_exertion == 8.0

    _patch(1001, {"perceived_exertion": None})
    row = _get(1001)
    assert row.user_notes == "Hard tempo"
    assert row.perceived_exertion is None


@pytest.mark.parametrize("bad_rpe", [0, -1, 0.5, 10.5, 11, float("nan"), float("inf")])
def test_rpe_validation_rejects_out_of_range(bad_rpe):
    with pytest.raises(ValidationError):
        NotesRequest.model_validate({"perceived_exertion": bad_rpe})


def test_notes_patch_404_for_missing_activity(tmp_db):
    with pytest.raises(HTTPException) as exc:
        _patch(999999, {"notes": "ghost", "perceived_exertion": 5})
    assert exc.value.status_code == 404


def test_strava_resync_does_not_overwrite_user_rpe_with_null(tmp_db, sample_activity):
    no_rpe = {**sample_activity, "perceived_exertion": None}
    db.upsert_activity(no_rpe)
    _patch(1001, {"perceived_exertion": 8})
    assert _get(1001).perceived_exertion == 8.0

    # Re-syncing from Strava with perceived_exertion=None keeps the athlete's logged RPE
    db.upsert_activity({**no_rpe, "name": "Renamed Run"})
    row = _get(1001)
    assert row.name == "Renamed Run"
    assert row.perceived_exertion == 8.0

    # When Strava sends a non-null RPE, it updates normally
    db.upsert_activity({**sample_activity, "perceived_exertion": 6.0})
    assert _get(1001).perceived_exertion == 6.0


def test_upsert_canonical_preserves_user_rpe_on_null(tmp_db):
    from strides_ai.activity_types import CardioActivity

    cardio = CardioActivity(
        id=3001,
        source="strava",
        name="Canonical Run",
        date="2026-06-15",
        sport_type="Run",
        distance_m=5000.0,
        moving_time_s=1500,
        perceived_exertion=None,
    )
    with Session(get_engine()) as session:
        crud.upsert_canonical(session, cardio)

    _patch(3001, {"perceived_exertion": 7})

    with Session(get_engine()) as session:
        crud.upsert_canonical(session, cardio)

    assert _get(3001).perceived_exertion == 7.0


def test_deep_dive_prompts_include_rpe_when_present():
    streams = {
        "time": [0, 60, 120, 180],
        "heartrate": [140, 145, 148, 150],
        "velocity_smooth": [3.0, 3.0, 3.0, 3.0],
        "cadence": [85, 85, 86, 86],
        "altitude": [100, 101, 102, 103],
    }
    activity = {
        "name": "Threshold Run",
        "date": "2026-06-15",
        "sport_type": "Run",
        "distance_m": 10_000.0,
        "moving_time_s": 3000,
        "perceived_exertion": 8.0,
        "user_notes": "Held steady on the hills",
    }
    condensed = condense_streams_for_deep_dive(streams, activity)
    brief = build_precomputed_brief(streams, activity)
    assert "Perceived exertion (RPE): 8/10" in condensed
    assert "Perceived exertion (RPE): 8/10" in brief

    activity_no_rpe = {**activity, "perceived_exertion": None}
    assert "Perceived exertion (RPE)" not in condense_streams_for_deep_dive(
        streams, activity_no_rpe
    )
    assert "Perceived exertion (RPE)" not in build_precomputed_brief(streams, activity_no_rpe)


def test_notes_rpe_http_boundary(tmp_db, sample_activity):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from strides_ai.api.routers.analysis import router as analysis_router

    app = FastAPI()
    app.include_router(analysis_router, prefix="/api")
    client = TestClient(app)

    db.upsert_activity(sample_activity)

    # Notes-only PATCH returns 204 and preserves existing RPE
    r = client.patch("/api/activities/1001/notes", json={"notes": "HTTP note"})
    assert r.status_code == 204
    assert r.content == b""
    assert _get(1001).user_notes == "HTTP note"
    assert _get(1001).perceived_exertion == 5.0

    # RPE update + explicit null clear
    r = client.patch("/api/activities/1001/notes", json={"perceived_exertion": 9})
    assert r.status_code == 204
    assert _get(1001).perceived_exertion == 9.0

    r = client.patch("/api/activities/1001/notes", json={"perceived_exertion": None})
    assert r.status_code == 204
    assert _get(1001).perceived_exertion is None

    # Out-of-range RPE returns 422
    r = client.patch("/api/activities/1001/notes", json={"perceived_exertion": 11})
    assert r.status_code == 422

    # Missing activity returns 404
    r = client.patch("/api/activities/999999/notes", json={"notes": "nope"})
    assert r.status_code == 404
