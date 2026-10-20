"""Version conversation destination and disclosed estimate JSON contracts."""

import sqlalchemy as sa

from alembic import op

revision = "20261020_0045"
down_revision = "20261020_0044"
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    for table in (
        "user_tasks",
        "rental_preference_turns",
        "rental_recommendation_snapshots",
        "rental_workflow_runs",
        "rental_workflow_events",
        "rental_workflow_tool_runs",
        "advisor_route_batches",
    ):
        # Scan all persisted JSON-bearing rows, including default-valued new keys.
        if op.get_bind().scalar(
            sa.text(
                f"SELECT EXISTS(SELECT 1 FROM {table} t WHERE to_jsonb(t)::text LIKE '%\"destination.frequent\"%' OR to_jsonb(t)::text LIKE '%\"commute.frequency\"%' OR to_jsonb(t)::text LIKE '%\"estimate_basis\"%')"
            )
        ):
            raise RuntimeError("Cannot downgrade persisted conversation/estimate JSON")
