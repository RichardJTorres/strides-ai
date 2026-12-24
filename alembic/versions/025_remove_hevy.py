"""Remove HEVY integration: drop exercise_templates and HEVY activity columns.

Writes a SQLite backup next to the database before mutating anything (aborts if backup fails),
resets a stored ``mode='lifting'`` setting to ``'running'``, deletes rows with ``source='hevy'``
(clearing their race-result links and leaving Strava-recorded ``WeightTraining`` activities intact),
drops ``exercise_templates``, and
drops the four HEVY-only columns from ``activities``.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "025"
down_revision = "024"
branch_labels = None
depends_on = None

_HEVY_COLUMNS = ("external_id", "exercises_json", "total_volume_kg", "total_sets")


def _backup(bind) -> None:
    db_path = bind.engine.url.database
    if not db_path or db_path == ":memory:":
        return
    backups = Path(db_path).parent / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    target = backups / f"activities-pre-025-{datetime.now():%Y%m%d-%H%M%S}.db"
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    if not target.exists() or target.stat().st_size == 0:
        raise RuntimeError(f"Pre-migration backup failed: {target}")


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    has_hevy_rows = False
    if "activities" in tables:
        existing_cols = {c["name"] for c in inspector.get_columns("activities")}
        if "source" in existing_cols:
            has_hevy_rows = bool(
                bind.execute(
                    sa.text("SELECT 1 FROM activities WHERE source = 'hevy' LIMIT 1")
                ).scalar()
            )
    has_templates = False
    if "exercise_templates" in tables:
        has_templates = bool(
            bind.execute(sa.text("SELECT 1 FROM exercise_templates LIMIT 1")).scalar()
        )
    has_lifting_mode = False
    if "settings" in tables:
        has_lifting_mode = bool(
            bind.execute(
                sa.text("SELECT 1 FROM settings WHERE key = 'mode' AND value = 'lifting' LIMIT 1")
            ).scalar()
        )

    if has_hevy_rows or has_templates or has_lifting_mode:
        _backup(bind)

    if "settings" in tables:
        bind.execute(
            sa.text(
                "UPDATE settings SET value = 'running' WHERE key = 'mode' AND value = 'lifting'"
            )
        )

    if "chat_turns" in tables:
        bind.execute(
            sa.text(
                "UPDATE chat_turns SET delivered = 1, "
                "status = CASE WHEN status = 'running' THEN 'interrupted' ELSE status END "
                "WHERE mode = 'lifting'"
            )
        )

    if "activities" in tables:
        existing_cols = {c["name"] for c in inspector.get_columns("activities")}
        if "source" in existing_cols:
            if "race_detail" in tables:
                bind.execute(
                    sa.text(
                        "UPDATE race_detail SET result_activity_id = NULL "
                        "WHERE result_activity_id IN ("
                        "SELECT id FROM activities WHERE source = 'hevy')"
                    )
                )
            bind.execute(sa.text("DELETE FROM activities WHERE source = 'hevy'"))
        for col in _HEVY_COLUMNS:
            if col in existing_cols:
                op.drop_column("activities", col)

    if "exercise_templates" in tables:
        op.drop_table("exercise_templates")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "activities" in tables:
        existing_cols = {c["name"] for c in inspector.get_columns("activities")}
        if "external_id" not in existing_cols:
            op.add_column("activities", sa.Column("external_id", sa.Text, nullable=True))
        if "exercises_json" not in existing_cols:
            op.add_column("activities", sa.Column("exercises_json", sa.Text, nullable=True))
        if "total_volume_kg" not in existing_cols:
            op.add_column("activities", sa.Column("total_volume_kg", sa.Float, nullable=True))
        if "total_sets" not in existing_cols:
            op.add_column("activities", sa.Column("total_sets", sa.Integer, nullable=True))

    if "exercise_templates" not in tables:
        op.create_table(
            "exercise_templates",
            sa.Column("id", sa.Text, primary_key=True),
            sa.Column("title", sa.Text, nullable=True),
            sa.Column("type", sa.Text, nullable=True),
            sa.Column("primary_muscle_group", sa.Text, nullable=True),
            sa.Column("secondary_muscle_groups", sa.Text, nullable=True),
            sa.Column("is_custom", sa.Integer, nullable=True),
            sa.Column("updated_at", sa.Text, server_default=sa.text("datetime('now')")),
        )
