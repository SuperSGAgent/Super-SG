"""Add durable service heartbeat evidence.

Revision ID: 20260915_0030
Revises: 20260915_0029
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260915_0030"
down_revision: str | None = "20260915_0029"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "service_heartbeats",
        sa.Column("service_name", sa.Text(), nullable=False),
        sa.Column("instance_id", sa.Text(), nullable=False),
        sa.Column("source_sha", sa.CHAR(40), nullable=False),
        sa.Column("status", sa.Text(), server_default="healthy", nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('healthy','draining','degraded')",
            name="ck_service_heartbeat_status",
        ),
        sa.PrimaryKeyConstraint("service_name", "instance_id"),
    )
    op.create_index(
        "ix_service_heartbeat_seen",
        "service_heartbeats",
        ["service_name", "last_seen_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_service_heartbeat_seen", table_name="service_heartbeats")
    op.drop_table("service_heartbeats")
