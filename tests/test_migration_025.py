"""Tests for migration 025: removing HEVY tables, columns, rows, and lifting mode."""

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlmodel import Session

from strides_ai.db import calendar as calendar_crud

REPO_ROOT = Path(__file__).resolve().parent.parent


def _alembic_cfg(db_path: Path) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def test_migration_025_backs_up_and_cleans_hevy_preserving_strava(tmp_path):
    db_path = tmp_path / "activities.db"
    cfg = _alembic_cfg(db_path)

    command.upgrade(cfg, "024")
    engine = sa.create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO settings (key, value) VALUES ('mode', 'lifting')"))
        conn.execute(
            sa.text(
                "INSERT INTO activities (id, name, date, sport_type, source, external_id, exercises_json, total_volume_kg, total_sets) "
                "VALUES (1001, 'Push Day', '2026-06-01', 'WeightTraining', 'hevy', 'uuid-1', '[]', 1200.0, 12)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO activities (id, name, date, sport_type, source, moving_time_s) "
                "VALUES (2002, 'Gym Session', '2026-06-02', 'WeightTraining', 'strava', 2700)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO exercise_templates (id, title, primary_muscle_group) "
                "VALUES ('tmpl-1', 'Bench Press', 'chest')"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO activity_streams (activity_id, streams_zlib, stream_keys, sample_count) "
                "VALUES (2002, X'789c', '[\"time\"]', 10)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO chat_turns (mode, status, delivered) VALUES ('lifting', 'running', 0)"
            )
        )
    engine.dispose()

    command.upgrade(cfg, "025")

    backups = list((tmp_path / "backups").glob("activities-pre-025-*.db"))
    assert len(backups) == 1 and backups[0].stat().st_size > 0

    engine = sa.create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        inspector = sa.inspect(conn)
        assert "exercise_templates" not in inspector.get_table_names()
        cols = {c["name"] for c in inspector.get_columns("activities")}
        assert not (cols & {"external_id", "exercises_json", "total_volume_kg", "total_sets"})
        mode = conn.execute(sa.text("SELECT value FROM settings WHERE key = 'mode'")).scalar()
        assert mode == "running"
        rows = conn.execute(sa.text("SELECT id, source, sport_type FROM activities")).fetchall()
        assert rows == [(2002, "strava", "WeightTraining")]
        streams = conn.execute(sa.text("SELECT activity_id FROM activity_streams")).fetchall()
        assert streams == [(2002,)]
        turn = conn.execute(
            sa.text("SELECT status, delivered FROM chat_turns WHERE mode = 'lifting'")
        ).fetchone()
        assert turn == ("interrupted", 1)
    engine.dispose()

    # Downgrade restores the schema cleanly.
    command.downgrade(cfg, "024")
    engine = sa.create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        inspector = sa.inspect(conn)
        assert "exercise_templates" in inspector.get_table_names()
        cols = {c["name"] for c in inspector.get_columns("activities")}
        assert {"external_id", "exercises_json", "total_volume_kg", "total_sets"}.issubset(cols)
    engine.dispose()


def test_migration_025_unlinks_hevy_race_results_and_keeps_races_editable(tmp_path):
    db_path = tmp_path / "activities.db"
    cfg = _alembic_cfg(db_path)
    command.upgrade(cfg, "024")
    engine = sa.create_engine(f"sqlite:///{db_path}")
    try:
        with engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO activities (id, date, sport_type, source) VALUES "
                    "(-1001, '2026-06-01', 'WeightTraining', 'hevy'), "
                    "(2002, '2026-06-01', 'WeightTraining', 'strava')"
                )
            )
        with Session(engine) as session:
            races = []
            for activity_id in (-1001, 2002, None):
                race = calendar_crud.create_entry(
                    session,
                    {"date": "2026-06-01", "kind": "race", "sport": "other", "title": "Race"},
                )
                calendar_crud.update_entry(session, race["id"], {"result_activity_id": activity_id})
                races.append(race["id"])

        command.upgrade(cfg, "025")

        with Session(engine) as session:
            for entry_id, expected_link in zip(races, (None, 2002, None)):
                race = calendar_crud.get_entry(session, entry_id)
                # The editor resubmits the stored result ID even for a title-only edit.
                edited = calendar_crud.update_entry(
                    session,
                    entry_id,
                    {"title": "Edited race", "result_activity_id": race["result_activity_id"]},
                )
                assert edited["title"] == "Edited race"
                assert edited["result_activity_id"] == expected_link
    finally:
        engine.dispose()
