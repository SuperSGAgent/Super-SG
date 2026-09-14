"""Add durable rental workflow runs, events, and tool jobs.

Revision ID: 20260914_0023
Revises: 20260914_0022
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260914_0023"
down_revision: str | None = "20260914_0022"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rental_workflow_runs",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "task_id",
            sa.UUID(),
            sa.ForeignKey("user_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("client_message_id", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("expected_preference_revision", sa.Integer(), nullable=False),
        sa.Column("resulting_preference_revision", sa.Integer()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("phase", sa.Text(), nullable=False),
        sa.Column("max_tool_calls", sa.Integer(), nullable=False),
        sa.Column("tool_calls_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("time_budget_ms", sa.Integer(), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_owner", sa.Text()),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "next_event_sequence", sa.Integer(), nullable=False, server_default="1"
        ),
        sa.Column(
            "release_id",
            sa.UUID(),
            sa.ForeignKey("agent_releases.id", ondelete="RESTRICT"),
        ),
        sa.Column(
            "response_payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("last_error_code", sa.Text()),
        sa.Column(
            "last_error_retryable",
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
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('running','completed','failed','cancelled')",
            name="ck_rental_workflow_run_status",
        ),
        sa.CheckConstraint(
            "phase IN ('understanding','validating','querying','clarifying','enriching','comparing','responding','completed','failed','cancelled')",
            name="ck_rental_workflow_run_phase",
        ),
        sa.CheckConstraint(
            "max_tool_calls >= 1", name="ck_rental_workflow_max_calls"
        ),
        sa.CheckConstraint(
            "tool_calls_used >= 0 AND tool_calls_used <= max_tool_calls",
            name="ck_rental_workflow_calls_used",
        ),
        sa.CheckConstraint(
            "time_budget_ms >= 1000", name="ck_rental_workflow_budget"
        ),
        sa.CheckConstraint(
            "attempt_count >= 1", name="ck_rental_workflow_attempts"
        ),
        sa.CheckConstraint(
            "next_event_sequence >= 1", name="ck_rental_workflow_event_sequence"
        ),
        sa.UniqueConstraint(
            "task_id", "client_message_id", name="uq_rental_workflow_run_message"
        ),
    )
    op.create_index(
        "ix_rental_workflow_task_created",
        "rental_workflow_runs",
        ["task_id", "created_at"],
    )
    op.create_index(
        "ix_rental_workflow_status_lease",
        "rental_workflow_runs",
        ["status", "lease_expires_at"],
    )
    op.create_table(
        "rental_workflow_events",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "run_id",
            sa.UUID(),
            sa.ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("phase", sa.Text(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "sequence >= 1", name="ck_rental_workflow_event_sequence"
        ),
        sa.UniqueConstraint(
            "run_id", "sequence", name="uq_rental_workflow_event_sequence"
        ),
    )
    op.create_index(
        "ix_rental_workflow_event_run_created",
        "rental_workflow_events",
        ["run_id", "created_at"],
    )
    op.create_table(
        "rental_workflow_tool_runs",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "run_id",
            sa.UUID(),
            sa.ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.UUID(),
            sa.ForeignKey("user_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.CHAR(length=64), nullable=False),
        sa.Column("tool_name", sa.Text(), nullable=False),
        sa.Column("tool_version", sa.Text(), nullable=False),
        sa.Column("required_permission", sa.Text(), nullable=False),
        sa.Column("execution_mode", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("phase", sa.Text(), nullable=False),
        sa.Column("parameters", postgresql.JSONB(), nullable=False),
        sa.Column(
            "result",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("expected_preference_revision", sa.Integer(), nullable=False),
        sa.Column("result_preference_revision", sa.Integer()),
        sa.Column("timeout_ms", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("lease_owner", sa.Text()),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.Text()),
        sa.Column("error_detail", sa.Text()),
        sa.Column(
            "retryable",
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
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('proposed','queued','running','retryable','succeeded','failed','cancelled','stale')",
            name="ck_rental_workflow_tool_status",
        ),
        sa.CheckConstraint(
            "execution_mode IN ('sync','async')",
            name="ck_rental_workflow_tool_execution_mode",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_rental_workflow_tool_attempts"
        ),
        sa.CheckConstraint(
            "max_attempts >= 1", name="ck_rental_workflow_tool_max_attempts"
        ),
        sa.CheckConstraint(
            "timeout_ms >= 100", name="ck_rental_workflow_tool_timeout"
        ),
        sa.UniqueConstraint(
            "run_id", "idempotency_key", name="uq_workflow_tool_idempotency"
        ),
    )
    op.create_index(
        "ix_rental_workflow_tool_queue",
        "rental_workflow_tool_runs",
        ["status", "available_at", "lease_expires_at"],
    )
    op.create_index(
        "ix_rental_workflow_tool_run",
        "rental_workflow_tool_runs",
        ["run_id", "created_at"],
    )
    op.add_column(
        "rental_preference_turns", sa.Column("workflow_run_id", sa.UUID())
    )
    op.create_foreign_key(
        "fk_rental_preference_turn_workflow",
        "rental_preference_turns",
        "rental_workflow_runs",
        ["workflow_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "uq_rental_preference_turn_workflow",
        "rental_preference_turns",
        ["workflow_run_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_rental_preference_turn_workflow",
        "rental_preference_turns",
        type_="unique",
    )
    op.drop_constraint(
        "fk_rental_preference_turn_workflow",
        "rental_preference_turns",
        type_="foreignkey",
    )
    op.drop_column("rental_preference_turns", "workflow_run_id")
    op.drop_index(
        "ix_rental_workflow_tool_run", table_name="rental_workflow_tool_runs"
    )
    op.drop_index(
        "ix_rental_workflow_tool_queue", table_name="rental_workflow_tool_runs"
    )
    op.drop_table("rental_workflow_tool_runs")
    op.drop_index(
        "ix_rental_workflow_event_run_created",
        table_name="rental_workflow_events",
    )
    op.drop_table("rental_workflow_events")
    op.drop_index(
        "ix_rental_workflow_status_lease", table_name="rental_workflow_runs"
    )
    op.drop_index(
        "ix_rental_workflow_task_created", table_name="rental_workflow_runs"
    )
    op.drop_table("rental_workflow_runs")
