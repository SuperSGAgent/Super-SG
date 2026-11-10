"""Task-local positive feedback, preserving existing audit and RLS."""
import sqlalchemy as sa

from alembic import op

revision = "20261110_0055"
down_revision = "20261025_0054"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_listing_feedback_action", "listing_feedback_events", type_="check")
    op.create_check_constraint("ck_listing_feedback_action", "listing_feedback_events",
        "action IN ('reject','restore','explain','like','unlike')")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM listing_feedback_events WHERE action IN ('like','unlike'))")):
        raise RuntimeError("Positive feedback history requires a compatible reader; preserve the audit")
    op.drop_constraint("ck_listing_feedback_action", "listing_feedback_events", type_="check")
    op.create_check_constraint("ck_listing_feedback_action", "listing_feedback_events",
        "action IN ('reject','restore','explain')")
