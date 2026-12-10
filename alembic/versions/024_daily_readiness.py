"""Daily subjective readiness check-ins (sleep, soreness, RHR, HRV, illness/niggle)."""

import sqlalchemy as sa
from alembic import op

revision = "024"
down_revision = "023"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "daily_readiness",
        sa.Column("date", sa.Text, primary_key=True),
        sa.Column("sleep_quality", sa.Integer, nullable=True),
        sa.Column("soreness", sa.Integer, nullable=True),
        sa.Column("resting_hr", sa.Integer, nullable=True),
        sa.Column("hrv_ms", sa.Float, nullable=True),
        sa.Column("niggle", sa.Boolean, nullable=False, server_default=sa.text("0")),
        sa.Column("illness", sa.Boolean, nullable=False, server_default=sa.text("0")),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("updated_at", sa.Text, server_default=sa.text("datetime('now')")),
    )


def downgrade():
    op.drop_table("daily_readiness")
