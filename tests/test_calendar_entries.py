"""Calendar entries: kinds, multiple entries per day, write invariants, atomic change sets."""

import json
import sqlite3

import pytest
from sqlmodel import Session

from strides_ai import db
from strides_ai.db import calendar as crud
from strides_ai.db.engine import get_engine

DAY = "2026-10-10"


def _create(**data):
    with Session(get_engine()) as s:
        return crud.create_entry(s, {"date": DAY, **data})


def _workout(wtype="Easy Run", **kw):
    return _create(kind="workout", workout_type=wtype, **kw)


def _update(entry_id, **patch):
    with Session(get_engine()) as s:
        return crud.update_entry(s, entry_id, patch)


def test_a_day_can_hold_several_entries(tmp_db):
    _workout("Easy Run", distance_km=5)
    _create(kind="race", title="Fall 10K", sport="run")
    _create(kind="travel", title="Flight to Denver")
    kinds = [r["kind"] for r in db.get_training_plan(DAY, DAY)]
    assert kinds == ["workout", "race", "travel"]


def test_race_reads_as_its_legacy_type_and_feeds_prefs(tmp_db):
    _create(kind="race", title="Fall 10K", sport="run", goal_time_s=2700)
    row = db.get_training_plan()[0]
    assert row["workout_type"] == "Running Race" and row["description"] == "Fall 10K"
    assert db.get_calendar_prefs()["races"][0]["target_time"] == "45:00"


def test_one_scored_workout_per_sport_per_day(tmp_db):
    _workout("Easy Run")
    with pytest.raises(crud.EntryError, match="already has a scored run"):
        _workout("Tempo Run")
    _workout("Easy Ride")  # a different sport is fine
    _workout("Yoga")
    _workout("Yoga")  # unscored types are unlimited


def test_strength_is_planned_by_time_and_shares_the_ambiguous_slot(tmp_db):
    _workout("Strength", duration_min=45)
    row = db.get_training_plan()[0]
    assert row["workout_type"] == "Strength" and row["duration_min"] == 45
    # Scored by presence, like Cross-Training and Intervals, so they share one slot per day.
    for other in ("Cross-Training", "Intervals", "Strength"):
        with pytest.raises(crud.EntryError, match="already has a scored ambiguous"):
            _workout(other)
    _workout("Easy Run", distance_km=5)  # a run is a different slot
    assert len(db.get_training_plan()) == 2


def test_moving_into_an_occupied_sport_slot_is_rejected(tmp_db):
    _workout("Easy Run")
    other = _create(kind="workout", workout_type="Long Run", date="2026-10-11")
    with pytest.raises(crud.EntryError):
        _update(other["id"], date=DAY)


def test_kind_is_immutable_and_details_are_validated(tmp_db):
    entry = _workout()
    with pytest.raises(crud.EntryError, match="kind cannot change"):
        _update(entry["id"], kind="race")
    with pytest.raises(crud.EntryError):
        _create(kind="rest", distance_km=5)
    with pytest.raises(crud.EntryError):
        _create(kind="nonsense")
    with pytest.raises(crud.EntryError):
        _create(kind="workout", workout_type="Underwater Basketweaving")
    with pytest.raises(crud.EntryError):
        _create(kind="race", sport="swim")
    assert len(db.get_training_plan()) == 1  # nothing half-written


def test_patch_distinguishes_omitted_from_null(tmp_db):
    entry = _workout(distance_km=5, intensity="easy", route_url="https://ridewithgps.com/routes/1")
    after = _update(entry["id"], duration_min=40)  # distance, intensity, route untouched
    assert (after["distance_km"], after["intensity"], after["route_url"]) == (
        5,
        "easy",
        "https://ridewithgps.com/routes/1",
    )
    cleared = _update(entry["id"], intensity=None)  # explicit null clears
    assert cleared["intensity"] is None and cleared["distance_km"] == 5


def test_structure_overrides_duration_and_is_dropped_for_runs(tmp_db):
    block = {"blocks": [{"kind": "steady", "duration_s": 1800, "pct": 0.8}]}
    ride = _workout("Indoor Ride", structure=block, duration_min=99)
    assert ride["duration_min"] == 30 and ride["structure_json"]
    run = _workout("Easy Run", structure=block)
    assert run["structure_json"] is None


def test_delete_removes_details_and_cascades(tmp_db):
    entry = _workout()
    race = _create(kind="race", title="R", sport="run")
    with Session(get_engine()) as s:
        crud.delete_entry(s, entry["id"])
    con = sqlite3.connect(db.DB_PATH)
    try:
        assert con.execute("select count(*) from workout_detail").fetchone()[0] == 0
        # With the foreign-key pragma on, deleting the parent row directly cascades.
        with get_engine().begin() as conn:
            conn.exec_driver_sql("DELETE FROM calendar_entry WHERE id = ?", (race["id"],))
        assert con.execute("select count(*) from race_detail").fetchone()[0] == 0
    finally:
        con.close()


def test_change_set_is_atomic(tmp_db):
    keep = _workout("Long Run")
    ops = [
        {"op": "delete", "id": keep["id"]},
        {"op": "create", "kind": "workout", "date": DAY, "workout_type": "Easy Ride"},
        {"op": "create", "kind": "race", "date": DAY, "sport": "swim"},  # invalid
    ]
    with Session(get_engine()) as s:
        with pytest.raises(crud.EntryError):
            crud.apply_changes(s, ops)
    plan = db.get_training_plan()
    assert [r["id"] for r in plan] == [keep["id"]]  # the delete was rolled back too


def test_change_set_replace_and_idempotent_retry(tmp_db):
    old = _workout("Long Run")
    ops = [
        {"op": "delete", "id": old["id"]},
        {"op": "create", "kind": "workout", "date": DAY, "workout_type": "Tempo Run"},
    ]
    first = db.apply_calendar_changes(ops, "req-1")
    again = db.apply_calendar_changes(ops, "req-1")  # a retry applies nothing new
    assert first == again and len(db.get_training_plan()) == 1
    assert db.get_training_plan()[0]["workout_type"] == "Tempo Run"


def test_stale_analysis_write_is_rejected(tmp_db):
    entry = _workout(distance_km=10)
    stale_hash = entry["inputs_hash"]
    _update(entry["id"], distance_km=12)  # inputs changed while the model was thinking
    with Session(get_engine()) as s:
        assert crud.save_workout_nutrition(s, entry["id"], {"x": 1}, stale_hash) is False
        fresh = crud.get_entry(s, entry["id"])["inputs_hash"]
        assert crud.save_workout_nutrition(s, entry["id"], {"x": 1}, fresh) is True
    assert json.loads(db.get_training_plan()[0]["nutrition_json"]) == {"x": 1}


def test_race_notes_keep_caches_but_distance_drops_them(tmp_db):
    race = _create(kind="race", title="R", sport="run", distance_km=10)
    with Session(get_engine()) as s:
        crud.save_workout_nutrition(s, race["id"], {"x": 1})
    _update(race["id"], notes="packet pickup at 3", priority="A")
    assert db.get_training_plan()[0]["nutrition_json"] is not None
    _update(race["id"], distance_km=21.1)
    assert db.get_training_plan()[0]["nutrition_json"] is None


def test_taxonomy_fixture_matches_kinds():
    """web/taxonomy.test.mjs asserts the same file against the frontend constants."""
    from pathlib import Path

    from strides_ai.kinds import taxonomy

    fixture = json.loads((Path(__file__).parent / "fixtures" / "taxonomy.json").read_text())
    t = taxonomy()
    assert fixture == {k: t[k] for k in fixture}


# ── review fixes ────────────────────────────────────────────────────────────────


def test_request_id_reused_for_different_changes_is_refused(tmp_db):
    one = [{"op": "create", "kind": "rest", "date": DAY}]
    two = [{"op": "create", "kind": "travel", "date": DAY}]
    db.apply_calendar_changes(one, "k")
    with pytest.raises(crud.EntryError, match="already used"):
        db.apply_calendar_changes(two, "k")
    assert len(db.get_training_plan()) == 1


def test_update_or_delete_without_an_id_is_a_clean_error(tmp_db):
    for op in ({"op": "delete"}, {"op": "update", "notes": "x"}):
        with pytest.raises(crud.EntryError):
            db.apply_calendar_changes([op])


def test_stale_write_is_caught_for_rows_with_no_stored_hash(tmp_db):
    entry = _workout(distance_km=10)
    with Session(get_engine()) as s:  # simulate a pre-migration row
        detail = s.get(crud.WorkoutDetail, entry["id"])
        detail.inputs_hash = None
        s.add(detail)
        s.commit()
        row = crud.get_entry(s, entry["id"])
        read_hash = crud.inputs_hash(row)
        crud.update_entry(s, entry["id"], {"distance_km": 12})
        assert crud.save_workout_nutrition(s, entry["id"], {"x": 1}, read_hash) is False


def test_race_result_must_be_a_same_day_activity_used_once(tmp_db):
    act = {
        "id": 7,
        "name": "Race",
        "start_date_local": f"{DAY}T07:00:00Z",
        "distance": 10_000.0,
        "moving_time": 2700,
        "elapsed_time": 2700,
        "total_elevation_gain": 0.0,
        "sport_type": "Run",
    }
    db.upsert_activity(act)
    db.upsert_activity({**act, "id": 8, "start_date_local": "2026-10-11T07:00:00Z"})
    a = _create(kind="race", title="A", sport="run")
    b = _create(kind="race", title="B", sport="run")
    assert _update(a["id"], result_activity_id=7)["result_activity_id"] == 7
    with pytest.raises(crud.EntryError, match="already linked"):
        _update(b["id"], result_activity_id=7)
    with pytest.raises(crud.EntryError, match="race day"):
        _update(b["id"], result_activity_id=8)
    with pytest.raises(crud.EntryError, match="race day"):
        _update(b["id"], result_activity_id=999)


def test_event_crud_validation_caches_and_coexistence(tmp_db):
    ev = _create(
        kind="event",
        title="Saturday Club Ride",
        sport="ride",
        distance_km=80.0,
        elevation_m=900.0,
        duration_min=180,
        intensity="moderate",
        route_url="https://ridewithgps.com/routes/42",
        notes="Meet at coffee shop at 7am",
    )
    assert ev["kind"] == "event"
    assert ev["workout_type"] == "Cycling Event"
    assert ev["description"] == "Saturday Club Ride"
    assert ev["duration_min"] == 180 and ev["intensity"] == "moderate"
    assert db.get_calendar_prefs()["races"] == []
    assert db.get_calendar_prefs()["events"][0]["name"] == "Saturday Club Ride"

    # Coexists freely with scored workouts of the same sport on the same day.
    _workout("Easy Ride", duration_min=45)
    assert len(db.get_training_plan(DAY, DAY)) == 2

    # Notes/priority keep nutrition cache; duration/distance changes drop it.
    with Session(get_engine()) as s:
        assert crud.save_workout_nutrition(s, ev["id"], {"calories_during": 600}) is True
    _update(ev["id"], notes="Bring 2 bottles", priority="B")
    assert db.get_training_plan(DAY, DAY)[0]["nutrition_json"] is not None
    _update(ev["id"], duration_min=210)
    assert db.get_training_plan(DAY, DAY)[0]["nutrition_json"] is None

    # Validation & cascading delete.
    with pytest.raises(crud.EntryError, match="event sport"):
        _create(kind="event", sport="swim")
    with pytest.raises(crud.EntryError, match="Event priority"):
        _create(kind="event", sport="ride", priority="Z")
    with Session(get_engine()) as s:
        crud.delete_entry(s, ev["id"])
    con = sqlite3.connect(db.DB_PATH)
    try:
        assert con.execute("select count(*) from event_detail").fetchone()[0] == 0
    finally:
        con.close()
