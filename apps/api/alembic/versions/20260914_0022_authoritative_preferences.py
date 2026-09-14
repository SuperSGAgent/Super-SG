"""Add authoritative rental preference state and accepted turns.

Revision ID: 20260914_0022
Revises: 20260913_0021
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260914_0022"
down_revision: str | None = "20260913_0021"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_tasks",
        sa.Column(
            "preference_state",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "user_tasks",
        sa.Column(
            "preference_revision", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "user_tasks", sa.Column("preference_updated_at", sa.DateTime(timezone=True))
    )
    op.add_column(
        "user_tasks",
        sa.Column(
            "conversation_turn_sequence",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_check_constraint(
        "ck_user_tasks_preference_revision", "user_tasks", "preference_revision >= 0"
    )
    op.create_check_constraint(
        "ck_user_tasks_conversation_turn_sequence",
        "user_tasks",
        "conversation_turn_sequence >= 0",
    )
    op.create_table(
        "rental_preference_turns",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "task_id",
            sa.UUID(),
            sa.ForeignKey("user_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("client_message_id", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("base_preference_revision", sa.Integer(), nullable=False),
        sa.Column("resulting_preference_revision", sa.Integer(), nullable=False),
        sa.Column("user_message", sa.Text(), nullable=False),
        sa.Column("assistant_reply", sa.Text(), nullable=False),
        sa.Column("patch", postgresql.JSONB(), nullable=False),
        sa.Column("preference_state", postgresql.JSONB(), nullable=False),
        sa.Column("response_payload", postgresql.JSONB(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column(
            "release_id",
            sa.UUID(),
            sa.ForeignKey("agent_releases.id", ondelete="RESTRICT"),
        ),
        sa.Column(
            "fallback_used",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "base_preference_revision >= 0",
            name="ck_rental_preference_turn_base_revision",
        ),
        sa.CheckConstraint(
            "resulting_preference_revision >= base_preference_revision",
            name="ck_rental_preference_turn_result_revision",
        ),
        sa.CheckConstraint("sequence >= 1", name="ck_rental_preference_turn_sequence"),
        sa.UniqueConstraint(
            "task_id", "client_message_id", name="uq_rental_preference_turn_message"
        ),
        sa.UniqueConstraint(
            "task_id", "sequence", name="uq_rental_preference_turn_sequence"
        ),
    )
    op.create_index(
        "ix_rental_preference_turn_task_created",
        "rental_preference_turns",
        ["task_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_rental_preference_turn_task_created",
        table_name="rental_preference_turns",
    )
    op.drop_table("rental_preference_turns")
    op.drop_constraint(
        "ck_user_tasks_conversation_turn_sequence", "user_tasks", type_="check"
    )
    op.drop_constraint("ck_user_tasks_preference_revision", "user_tasks", type_="check")
    op.drop_column("user_tasks", "conversation_turn_sequence")
    op.drop_column("user_tasks", "preference_updated_at")
    op.drop_column("user_tasks", "preference_revision")
    op.drop_column("user_tasks", "preference_state")
