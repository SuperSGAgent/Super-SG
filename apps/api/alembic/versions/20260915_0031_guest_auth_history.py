"""Add Guest task retention and one-time account claims.

Revision ID: 20260915_0031
Revises: 20260915_0030
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260915_0031"
down_revision: str | None = "20260915_0030"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_tasks",
        sa.Column("is_guest", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "user_tasks", sa.Column("retention_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_user_tasks_guest_retention",
        "user_tasks",
        "(is_guest AND retention_expires_at IS NOT NULL) OR "
        "(NOT is_guest AND retention_expires_at IS NULL)",
    )
    op.create_index(
        "ix_user_tasks_guest_retention",
        "user_tasks",
        ["is_guest", "retention_expires_at"],
    )
    op.create_table(
        "guest_account_claims",
        sa.Column("guest_user_id", sa.Text(), nullable=False),
        sa.Column("account_user_id", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Text(), nullable=False),
        sa.Column("task_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "guest_user_id <> account_user_id", name="ck_guest_account_claim_distinct"
        ),
        sa.PrimaryKeyConstraint("guest_user_id"),
    )
    op.create_index(
        "ix_guest_account_claim_account_created",
        "guest_account_claims",
        ["account_user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_guest_account_claim_account_created", table_name="guest_account_claims"
    )
    op.drop_table("guest_account_claims")
    op.drop_index("ix_user_tasks_guest_retention", table_name="user_tasks")
    op.drop_constraint("ck_user_tasks_guest_retention", "user_tasks", type_="check")
    op.drop_column("user_tasks", "retention_expires_at")
    op.drop_column("user_tasks", "is_guest")
