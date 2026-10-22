"""Version semantic preference JSON, retaining old snapshots unchanged."""
import sqlalchemy as sa

from alembic import op

revision = "20261022_0047"
down_revision = "20261021_0046"
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    for table in (
        "user_tasks", "rental_preference_turns", "rental_recommendation_snapshots",
        "rental_workflow_runs", "rental_workflow_events", "rental_workflow_tool_runs",
    ):
        if op.get_bind().scalar(sa.text(
            f"SELECT EXISTS(SELECT 1 FROM {table} t WHERE to_jsonb(t)::text LIKE '%\"budget.target_monthly_sgd\"%' OR to_jsonb(t)::text LIKE '%\"household.pets\"%')"
        )):
            raise RuntimeError("Cannot downgrade persisted semantic preference JSON")
