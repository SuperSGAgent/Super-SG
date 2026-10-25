"""Mark approximate move-in JSON compatibility and fence unsafe downgrade."""
import sqlalchemy as sa

from alembic import op

revision = "20261025_0054"
down_revision = "20261025_0053"
branch_labels = None
depends_on = None


def upgrade():
    # Typed JSON shape only: no historical payload or source row is rewritten.
    pass


def downgrade():
    bind = op.get_bind()
    for table in ("user_tasks", "rental_preference_turns", "rental_recommendation_snapshots",
                  "renter_preference_memories", "rental_workflow_tool_runs", "rental_workflow_events"):
        if bind.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table} t WHERE jsonb_path_exists(to_jsonb(t), '$.**.approximate'))")):
            raise RuntimeError("approximate move-in history requires a compatible reader; preserve data and use a compatible rollback")
