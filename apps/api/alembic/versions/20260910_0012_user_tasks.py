"""Persist authenticated user conversation tasks.

Revision ID: 20260910_0012
Revises: 20260909_0011
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260910_0012"
down_revision = "20260909_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("task_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column(
            "state",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "last_activity_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "task_type IN ('find_home','list_property')",
            name="ck_user_tasks_type",
        ),
        sa.CheckConstraint(
            "status IN ('active','completed','archived')",
            name="ck_user_tasks_status",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_user_tasks_revision"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_user_tasks_user_activity",
        "user_tasks",
        ["user_id", "last_activity_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_user_tasks_user_activity", table_name="user_tasks")
    op.drop_table("user_tasks")
