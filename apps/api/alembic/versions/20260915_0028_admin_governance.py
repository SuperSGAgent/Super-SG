"""Add administrator governance, evaluation, budgets and runtime controls.

Revision ID: 20260915_0028
Revises: 20260915_0027
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260915_0028"
down_revision: str | None = "20260915_0027"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "llm_provider_configs",
        sa.Column(
            "pricing",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.drop_constraint("ck_agent_release_status", "agent_releases", type_="check")
    op.execute(
        """
        UPDATE agent_releases
        SET status = CASE
            WHEN status = 'published' AND is_default THEN 'active'
            WHEN status = 'published' THEN 'staged'
            ELSE status
        END
        """
    )
    op.create_check_constraint(
        "ck_agent_release_status",
        "agent_releases",
        "status IN ('draft','evaluated','staged','active','retired')",
    )
    op.alter_column("agent_releases", "status", server_default="draft")

    op.create_table(
        "agent_evaluation_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("release_id", sa.UUID(), nullable=False),
        sa.Column("dataset_version", sa.Text(), nullable=False),
        sa.Column("artifact_sha256", sa.CHAR(64), nullable=False),
        sa.Column("threshold_version", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(), nullable=False),
        sa.Column("failures", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('passed','failed')", name="ck_agent_evaluation_status"),
        sa.ForeignKeyConstraint(["release_id"], ["agent_releases.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_evaluation_release_created",
        "agent_evaluation_runs",
        ["release_id", "created_at"],
    )
    op.create_table(
        "agent_runtime_controls",
        sa.Column("control_key", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("monthly_token_budget", sa.BigInteger(), nullable=True),
        sa.Column("monthly_cost_microusd_budget", sa.BigInteger(), nullable=True),
        sa.Column("updated_by", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("control_key"),
    )
    controls = sa.table(
        "agent_runtime_controls",
        sa.column("control_key", sa.Text()),
        sa.column("enabled", sa.Boolean()),
        sa.column("updated_by", sa.Text()),
        sa.column("reason", sa.Text()),
    )
    op.bulk_insert(
        controls,
        [
            {"control_key": key, "enabled": True, "updated_by": "migration", "reason": "M09 initial safe default"}
            for key in (
                "llm.completion",
                "provider.openai",
                "provider.grok",
                "provider.openai_compatible",
                "provider.local",
            )
        ],
    )
    op.create_table(
        "admin_governance_audit",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_admin_governance_audit_created",
        "admin_governance_audit",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_admin_governance_audit_created", table_name="admin_governance_audit")
    op.drop_table("admin_governance_audit")
    op.drop_table("agent_runtime_controls")
    op.drop_index("ix_agent_evaluation_release_created", table_name="agent_evaluation_runs")
    op.drop_table("agent_evaluation_runs")
    op.drop_constraint("ck_agent_release_status", "agent_releases", type_="check")
    op.execute(
        """
        UPDATE agent_releases
        SET status = CASE
            WHEN status IN ('active','staged') THEN 'published'
            WHEN status = 'evaluated' THEN 'draft'
            ELSE status
        END
        """
    )
    op.create_check_constraint(
        "ck_agent_release_status",
        "agent_releases",
        "status IN ('draft','published','retired')",
    )
    op.alter_column("agent_releases", "status", server_default="published")
    op.drop_column("llm_provider_configs", "pricing")
