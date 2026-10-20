"""Private renter feedback audit; versions reuse typed task/snapshot context.

Revision ID: 20261020_0043
Revises: 20261020_0042
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261020_0043"
down_revision = "20261020_0042"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "listing_feedback_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("listing_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_hash", sa.CHAR(64), nullable=False),
        sa.Column("feedback_revision", sa.Integer(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("is_rejected", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("source_title", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "task_id", "client_request_id", name="uq_listing_feedback_request"
        ),
        sa.UniqueConstraint(
            "task_id", "feedback_revision", name="uq_listing_feedback_revision"
        ),
        sa.CheckConstraint(
            "action IN ('reject','restore','explain')",
            name="ck_listing_feedback_action",
        ),
        sa.CheckConstraint(
            "feedback_revision >= 1", name="ck_listing_feedback_revision"
        ),
    )
    op.create_index(
        "ix_listing_feedback_task_listing",
        "listing_feedback_events",
        ["task_id", "listing_id", sa.text("feedback_revision DESC")],
    )
    op.execute("ALTER TABLE listing_feedback_events ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON listing_feedback_events FROM PUBLIC")
    for role in ("anon", "authenticated"):
        if op.get_bind().scalar(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname=:role"), {"role": role}
        ):
            op.execute(f'REVOKE ALL ON listing_feedback_events FROM "{role}"')


def downgrade():
    contexts_exist = op.get_bind().scalar(
        sa.text("""
        SELECT EXISTS(SELECT 1 FROM user_tasks
            WHERE preference_state #> '{consultation,listing_feedback}' IS NOT NULL)
        OR EXISTS(SELECT 1 FROM rental_preference_turns
            WHERE preference_state #> '{consultation,listing_feedback}' IS NOT NULL)
        OR EXISTS(SELECT 1 FROM rental_recommendation_snapshots
            WHERE response_payload #> '{binding,feedback_revision}' IS NOT NULL)
    """)
    )
    if contexts_exist or op.get_bind().scalar(
        sa.text("SELECT count(*) FROM listing_feedback_events")
    ):
        raise RuntimeError(
            "Cannot downgrade populated listing feedback audit or typed context"
        )
    op.drop_table("listing_feedback_events")
