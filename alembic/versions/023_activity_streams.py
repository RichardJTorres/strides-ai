"""Add activity_streams table for local compressed Strava time-series caching.

Persisting streams on sync lets reanalysis (e.g. after max HR changes), Deep Dives,
activity stream charts, and local best-effort PR computation run without re-fetching
from Strava's rate-limited API.
"""

import sqlalchemy as sa
from alembic import op

revision = "023"
down_revision = "022"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "activity_streams",
        sa.Column(
            "activity_id",
            sa.Integer(),
            sa.ForeignKey("activities.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("streams_zlib", sa.LargeBinary(), nullable=False),
        sa.Column("stream_keys", sa.Text(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("best_efforts_json", sa.Text(), nullable=True),
        sa.Column(
            "fetched_at",
            sa.Text(),
            nullable=True,
            server_default=sa.text("datetime('now')"),
        ),
    )


def downgrade():
    op.drop_table("activity_streams")
