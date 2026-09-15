"""Add integrated shadow and canary rollout evidence.

Revision ID: 20260915_0029
Revises: 20260915_0028
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260915_0029"
down_revision: str | None = "20260915_0028"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_rollouts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("release_id", sa.UUID(), nullable=False),
        sa.Column("baseline_release_id", sa.UUID(), nullable=False),
        sa.Column("phase", sa.Text(), server_default="shadow", nullable=False),
        sa.Column("status", sa.Text(), server_default="running", nullable=False),
        sa.Column("authorized_task_ids", postgresql.JSONB(), nullable=False),
        sa.Column("shadow_percent", sa.Integer(), server_default="100", nullable=False),
        sa.Column("canary_percent", sa.Integer(), server_default="10", nullable=False),
        sa.Column("minimum_samples", sa.Integer(), server_default="10", nullable=False),
        sa.Column("metrics", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("source_sha", sa.CHAR(40), nullable=False),
        sa.Column("database_revision", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("phase_started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("phase IN ('shadow','canary','production','completed','rolled_back')", name="ck_agent_rollout_phase"),
        sa.CheckConstraint("status IN ('running','paused','completed','rolled_back')", name="ck_agent_rollout_status"),
        sa.CheckConstraint("shadow_percent BETWEEN 0 AND 100 AND canary_percent BETWEEN 0 AND 100", name="ck_agent_rollout_percentages"),
        sa.CheckConstraint("minimum_samples >= 10", name="ck_agent_rollout_minimum_samples"),
        sa.ForeignKeyConstraint(["release_id"], ["agent_releases.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["baseline_release_id"], ["agent_releases.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_agent_rollout_running",
        "agent_rollouts",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_table(
        "agent_rollout_observations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("rollout_id", sa.UUID(), nullable=False),
        sa.Column("workflow_run_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("release_id", sa.UUID(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("structured_success", sa.Boolean(), nullable=False),
        sa.Column("tool_success", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("hard_violation", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("unsupported_claim", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_cost_microusd", sa.BigInteger(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("mode IN ('shadow','canary')", name="ck_agent_rollout_observation_mode"),
        sa.ForeignKeyConstraint(["rollout_id"], ["agent_rollouts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workflow_run_id"], ["rental_workflow_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["user_tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["release_id"], ["agent_releases.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rollout_id", "workflow_run_id", "mode", name="uq_agent_rollout_observation_run_mode"),
    )
    op.create_index(
        "ix_agent_rollout_observation_rollout",
        "agent_rollout_observations",
        ["rollout_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_rollout_observation_rollout", table_name="agent_rollout_observations")
    op.drop_table("agent_rollout_observations")
    op.drop_index("uq_agent_rollout_running", table_name="agent_rollouts")
    op.drop_table("agent_rollouts")
