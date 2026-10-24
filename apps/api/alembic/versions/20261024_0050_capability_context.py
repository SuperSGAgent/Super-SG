"""Independent server-owned capability state and conversation history."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261024_0050"
down_revision = "20261024_0049"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_user_tasks_type", "user_tasks", type_="check")
    op.create_check_constraint("ck_user_tasks_type", "user_tasks", "task_type IN ('find_home','list_property','journey')")
    op.create_table("capability_task_states",
        sa.Column("task_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("user_tasks.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("module", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint("revision >= 0", name="ck_capability_state_revision"))
    op.create_table("capability_turns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("module", sa.Text(), nullable=False),
        sa.Column("client_message_id", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("user_message", sa.Text(), nullable=False),
        sa.Column("assistant_reply", sa.Text(), nullable=False),
        sa.Column("response", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("task_id", "client_message_id", name="uq_capability_turn_message"),
        sa.UniqueConstraint("task_id", "sequence", name="uq_capability_turn_sequence"))


def downgrade():
    for table in ("capability_task_states", "capability_turns"):
        if op.get_bind().scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
            raise RuntimeError("Cannot downgrade persisted capability contexts/history")
    for table in ("llm_policy_profiles", "llm_behavior_profiles", "agent_releases"):
        if op.get_bind().scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM {table} t WHERE to_jsonb(t)::text LIKE '%\"enabled_capabilities\"%' OR to_jsonb(t)::text LIKE '%\"capability_conversation\"%')")):
            raise RuntimeError("Cannot downgrade persisted capability policy/prompt JSON")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM user_tasks WHERE task_type='journey')")):
        raise RuntimeError("Cannot downgrade independent journey tasks")
    op.drop_table("capability_turns")
    op.drop_table("capability_task_states")
    op.drop_constraint("ck_user_tasks_type", "user_tasks", type_="check")
    op.create_check_constraint("ck_user_tasks_type", "user_tasks", "task_type IN ('find_home','list_property')")
