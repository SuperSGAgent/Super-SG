"""Account-scoped explicit renter preference memory.

Revision ID: 20261020_0042
Revises: 20261020_0041
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261020_0042"
down_revision = "20261020_0041"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "renter_preference_memories",
        sa.Column("user_id", sa.Text(), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "entries",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("revision >= 0", name="ck_renter_memory_revision"),
    )

    op.execute("ALTER TABLE renter_preference_memories ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON renter_preference_memories FROM PUBLIC")
    for role in ("anon", "authenticated"):
        if op.get_bind().scalar(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname=:name"), {"name": role}
        ):
            op.execute(f'REVOKE ALL ON renter_preference_memories FROM "{role}"')


def downgrade():
    if op.get_bind().scalar(
        sa.text(
            "SELECT count(*) FROM renter_preference_memories WHERE entries <> '{}'::jsonb"
        )
    ):
        raise RuntimeError("Cannot downgrade populated renter memory")
    op.drop_table("renter_preference_memories")
