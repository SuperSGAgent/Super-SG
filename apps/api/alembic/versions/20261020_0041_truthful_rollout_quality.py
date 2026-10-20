"""Unknown rollout quality is not a successful measurement.

Revision ID: 20261020_0041
Revises: 20261020_0040
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261020_0041"
down_revision = "20261020_0040"
branch_labels = None
depends_on = None

FIELDS = ("tool_success", "hard_violation", "unsupported_claim")


def upgrade():
    op.add_column(
        "agent_rollout_observations",
        sa.Column(
            "quality_evidence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    for field in FIELDS:
        op.alter_column(
            "agent_rollout_observations", field, nullable=True, server_default=None
        )
    op.execute(
        "UPDATE agent_rollout_observations SET quality_evidence="
        "jsonb_build_object('legacy_unmeasured',jsonb_build_object("
        "'tool_success',tool_success,'hard_violation',hard_violation,"
        "'unsupported_claim',unsupported_claim)),"
        "tool_success=CASE WHEN tool_success IS FALSE THEN false ELSE NULL END,"
        "hard_violation=CASE WHEN hard_violation IS TRUE THEN true ELSE NULL END,"
        "unsupported_claim=CASE WHEN unsupported_claim IS TRUE THEN true ELSE NULL END"
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM agent_rollout_observations")):
        raise RuntimeError("Cannot downgrade populated rollout quality evidence")
    for field in FIELDS:
        op.alter_column(
            "agent_rollout_observations",
            field,
            nullable=False,
            server_default=sa.true() if field == "tool_success" else sa.false(),
        )
    op.drop_column("agent_rollout_observations", "quality_evidence")
