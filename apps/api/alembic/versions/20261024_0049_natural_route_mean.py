"""Keep older strict readers from loading new mean travel attribution."""
import sqlalchemy as sa

from alembic import op

revision = "20261024_0049"
down_revision = "20261024_0048"
branch_labels = None
depends_on = None

def upgrade():
    pass

def downgrade():
    for table in ("user_tasks", "rental_preference_turns", "rental_recommendation_snapshots", "rental_workflow_runs", "rental_workflow_events", "rental_workflow_tool_runs"):
        if op.get_bind().scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM {table} t WHERE to_jsonb(t)::text LIKE '%\"route_mean\"%')")):
            raise RuntimeError("Cannot downgrade persisted SPEC078 mean route JSON")
