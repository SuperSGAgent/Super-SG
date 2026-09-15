"""persist revision-bound recommendation snapshots

Revision ID: 20260915_0027
Revises: 20260914_0026
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260915_0027"
down_revision: str | None = "20260914_0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rental_recommendation_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("preference_revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("catalog_revision", sa.Text(), nullable=False),
        sa.Column("rule_set_version", sa.Text(), nullable=False),
        sa.Column("score_version", sa.Text(), nullable=False),
        sa.Column("request_payload", postgresql.JSONB(), nullable=False),
        sa.Column("response_payload", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("workflow_run_id", name="uq_recommendation_snapshot_run"),
        sa.CheckConstraint(
            "preference_revision >= 0", name="ck_recommendation_preference_revision"
        ),
        sa.CheckConstraint(
            "status IN ('results','no_results','ambiguous')",
            name="ck_recommendation_status",
        ),
    )
    op.create_index(
        "ix_recommendation_snapshot_task_revision",
        "rental_recommendation_snapshots",
        ["task_id", "preference_revision", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_recommendation_snapshot_task_revision",
        table_name="rental_recommendation_snapshots",
    )
    op.drop_table("rental_recommendation_snapshots")
