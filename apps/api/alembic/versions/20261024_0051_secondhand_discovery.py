"""Private source-reported secondhand inventory; no transactions or publication."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261024_0051"
down_revision = "20261024_0050"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_user_tasks_type", "user_tasks", type_="check")
    op.create_check_constraint("ck_user_tasks_type", "user_tasks", "task_type IN ('find_home','list_property','journey','secondhand')")
    op.create_table("secondhand_products",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_user_id", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("import_hash", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("asking_price_sgd", sa.Numeric(14, 2), nullable=True),
        sa.Column("price_basis", sa.Text(), nullable=False),
        sa.Column("offered_quantity", sa.Integer(), nullable=True),
        sa.Column("condition", sa.Text(), nullable=False),
        sa.Column("collection_area", sa.Text(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_user_id", "source_id", name="uq_secondhand_owner_source"),
        sa.CheckConstraint("status IN ('active','withdrawn')", name="ck_secondhand_status"),
        sa.CheckConstraint("version >= 1", name="ck_secondhand_version"),
        sa.CheckConstraint("offered_quantity IS NULL OR offered_quantity > 0", name="ck_secondhand_quantity"),
        sa.CheckConstraint("price_basis IN ('item','bundle','unknown')", name="ck_secondhand_price_basis"),
        sa.CheckConstraint("condition IN ('new','like_new','good','fair','unknown')", name="ck_secondhand_condition"),
        sa.CheckConstraint("category IN ('chair','desk','computer','bicycle','appliance','other')", name="ck_secondhand_category"),
        sa.CheckConstraint("asking_price_sgd IS NULL OR asking_price_sgd >= 0", name="ck_secondhand_price"))
    op.create_index("ix_secondhand_owner_status", "secondhand_products", ["owner_user_id", "status"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM secondhand_products) OR EXISTS (SELECT 1 FROM user_tasks WHERE task_type='secondhand')")):
        raise RuntimeError("Cannot downgrade persisted secondhand inventory/tasks")
    op.drop_table("secondhand_products")
    op.drop_constraint("ck_user_tasks_type", "user_tasks", type_="check")
    op.create_check_constraint("ck_user_tasks_type", "user_tasks", "task_type IN ('find_home','list_property','journey')")
