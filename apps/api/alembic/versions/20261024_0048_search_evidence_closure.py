"""Typed preference JSON for bedroom bonuses and recurring local commute times."""
import sqlalchemy as sa

from alembic import op

revision = "20261024_0048"
down_revision = "20261022_0047"
branch_labels = None
depends_on = None


def upgrade():
    # Existing rows retain their original shape; new readers accept old JSON.
    pass


def downgrade():
    for table in (
        "user_tasks", "rental_preference_turns", "rental_recommendation_snapshots",
        "rental_workflow_runs", "rental_workflow_events", "rental_workflow_tool_runs",
    ):
        if op.get_bind().scalar(sa.text(
            f"SELECT EXISTS(SELECT 1 FROM {table} t WHERE to_jsonb(t)::text LIKE '%\"bedrooms.preferred\"%' OR to_jsonb(t)::text LIKE '%\"commute.recurring_schedule\"%' OR to_jsonb(t)::text LIKE '%\"selected_commute_coverage\"%')"
        )):
            raise RuntimeError("Cannot downgrade persisted SPEC077 typed preference/coverage JSON")
