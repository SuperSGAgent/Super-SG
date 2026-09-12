"""Add durable audit history for administrator listing changes.

Revision ID: 20260912_0016
Revises: 20260912_0015
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260912_0016"
down_revision: str | None = "20260912_0015"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "listing_admin_audit",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("listing_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("actor_subject", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("before_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("after_snapshot", postgresql.JSONB()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "action IN ('updated','deleted')", name="ck_listing_admin_audit_action"
        ),
    )
    op.create_index(
        "ix_listing_admin_audit_listing_created",
        "listing_admin_audit",
        ["listing_id", "created_at"],
    )
    op.execute("""
        UPDATE acquisition_sources
        SET configuration=jsonb_set(
          COALESCE(configuration, '{}'::jsonb),
          '{parserVersion}', '"shichengzufang-html-v2"'::jsonb, true
        ), updated_at=now()
        WHERE adapter_key='shichengzufang'
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_listing_observation_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
          IF TG_OP='DELETE'
             AND current_setting('app.admin_hard_delete', true)='on' THEN
            RETURN OLD;
          END IF;
          RAISE EXCEPTION 'listing observations are immutable';
        END;
        $$ LANGUAGE plpgsql
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_listing_observation_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
          RAISE EXCEPTION 'listing observations are immutable';
        END;
        $$ LANGUAGE plpgsql
    """)
    op.execute("""
        UPDATE acquisition_sources
        SET configuration=jsonb_set(
          COALESCE(configuration, '{}'::jsonb),
          '{parserVersion}', '"shichengzufang-html-v1"'::jsonb, true
        ), updated_at=now()
        WHERE adapter_key='shichengzufang'
          AND configuration->>'parserVersion'='shichengzufang-html-v2'
    """)
    op.drop_index(
        "ix_listing_admin_audit_listing_created", table_name="listing_admin_audit"
    )
    op.drop_table("listing_admin_audit")
