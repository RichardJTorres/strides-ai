"""Add event_detail table for non-race calendar events (group rides, gran fondos, etc.)."""

import sqlalchemy as sa
from alembic import op

revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "event_detail",
        sa.Column(
            "entry_id",
            sa.Integer(),
            sa.ForeignKey("calendar_entry.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("sport", sa.Text(), nullable=False, server_default="other"),
        sa.Column("distance_km", sa.Float(), nullable=True),
        sa.Column("elevation_m", sa.Float(), nullable=True),
        sa.Column("duration_min", sa.Integer(), nullable=True),
        sa.Column("intensity", sa.Text(), nullable=True),
        sa.Column("priority", sa.Text(), nullable=True),
        sa.Column("route_url", sa.Text(), nullable=True),
        sa.Column("route_analysis_json", sa.Text(), nullable=True),
        sa.Column("route_analyzed_at", sa.Text(), nullable=True),
        sa.Column("route_analysis_model", sa.Text(), nullable=True),
        sa.Column("nutrition_json", sa.Text(), nullable=True),
        sa.Column("inputs_hash", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("event_detail")
