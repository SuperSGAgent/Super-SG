"""Advance restored acquisition event identity past retained history.

Revision ID: 20261021_0046
Revises: 20261020_0045
"""

import sqlalchemy as sa

from alembic import op

revision = "20261021_0046"
down_revision = "20261020_0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    # Wait for existing event writers and block new inserts during alignment.
    # setval is not rolled back by PostgreSQL, so never move it backwards.
    connection.execute(
        sa.text("LOCK TABLE acquisition_job_events IN SHARE ROW EXCLUSIVE MODE")
    )
    sequence = connection.scalar(
        sa.text("SELECT pg_get_serial_sequence('acquisition_job_events','id')")
    )
    maximum = connection.scalar(sa.text("SELECT max(id) FROM acquisition_job_events"))
    if sequence is None or maximum is None:
        return
    last = connection.scalar(
        sa.text("SELECT pg_sequence_last_value(CAST(:sequence AS regclass))"),
        {"sequence": sequence},
    )
    if last is None or last <= maximum:
        connection.execute(
            sa.text("SELECT setval(CAST(:sequence AS regclass),:value,true)"),
            {"sequence": sequence, "value": maximum},
        )


def downgrade() -> None:
    # Advancing an identity is compatible with old code; reverting would risk
    # a duplicate primary key and would not restore any historical data.
    pass
