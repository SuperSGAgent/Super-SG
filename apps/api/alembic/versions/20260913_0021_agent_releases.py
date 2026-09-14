"""Add immutable agent releases and versioned behavior/policy profiles.

Revision ID: 20260913_0021
Revises: 20260913_0020
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260913_0021"
down_revision: str | None = "20260913_0020"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "llm_provider_configs",
        sa.Column(
            "capabilities",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "llm_provider_configs",
        sa.Column(
            "data_egress_policy",
            sa.Text(),
            server_default="configured_endpoint",
            nullable=False,
        ),
    )
    op.create_table(
        "llm_behavior_profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("configuration", postgresql.JSONB(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", "version", name="uq_llm_behavior_name_version"),
    )
    op.create_table(
        "llm_policy_profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("configuration", postgresql.JSONB(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", "version", name="uq_llm_policy_name_version"),
    )
    op.create_table(
        "agent_releases",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), server_default="published", nullable=False),
        sa.Column(
            "is_default", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column("model_profile_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("fallback_model_profile_snapshot", postgresql.JSONB(), nullable=True),
        sa.Column("behavior_profile_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("policy_profile_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column(
            "protocol_version",
            sa.Text(),
            server_default="agent-runtime-v1",
            nullable=False,
        ),
        sa.Column(
            "evaluation_summary",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("activated_by", sa.Text(), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft','published','retired')", name="ck_agent_release_status"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", "version", name="uq_agent_release_name_version"),
    )
    op.create_index(
        "uq_agent_release_default",
        "agent_releases",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_table(
        "agent_release_audit",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("release_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["release_id"], ["agent_releases.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_release_audit_release",
        "agent_release_audit",
        ["release_id", "created_at"],
    )
    op.add_column("user_tasks", sa.Column("agent_release_id", sa.UUID(), nullable=True))
    op.add_column(
        "user_tasks",
        sa.Column(
            "agent_release_assigned_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.create_foreign_key(
        "fk_user_tasks_agent_release",
        "user_tasks",
        "agent_releases",
        ["agent_release_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_user_tasks_agent_release", "user_tasks", ["agent_release_id"])


def downgrade() -> None:
    op.drop_index("ix_user_tasks_agent_release", table_name="user_tasks")
    op.drop_constraint("fk_user_tasks_agent_release", "user_tasks", type_="foreignkey")
    op.drop_column("user_tasks", "agent_release_assigned_at")
    op.drop_column("user_tasks", "agent_release_id")
    op.drop_index("ix_agent_release_audit_release", table_name="agent_release_audit")
    op.drop_table("agent_release_audit")
    op.drop_index("uq_agent_release_default", table_name="agent_releases")
    op.drop_table("agent_releases")
    op.drop_table("llm_policy_profiles")
    op.drop_table("llm_behavior_profiles")
    op.drop_column("llm_provider_configs", "data_egress_policy")
    op.drop_column("llm_provider_configs", "capabilities")
