"""Add tenant-scoped commute destinations and route cache.

Revision ID: 20260914_0026
Revises: 20260914_0025
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260914_0026"
down_revision: str | None = "20260914_0025"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "commute_destinations",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("task_id", sa.UUID(), sa.ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("source_preference_revision", sa.Integer(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("standardized_address", sa.Text()),
        sa.Column("postal_code", sa.Text()),
        sa.Column("latitude", sa.Numeric(9, 6)),
        sa.Column("longitude", sa.Numeric(9, 6)),
        sa.Column("precision", sa.Text(), nullable=False),
        sa.Column("ambiguous", sa.Boolean(), nullable=False),
        sa.Column("candidates", postgresql.JSONB(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_version", sa.Text(), nullable=False),
        sa.Column("confirmed_by_user", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purge_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("task_id", "kind", "revision", name="uq_commute_destination_revision"),
        sa.CheckConstraint("kind IN ('school','workplace','custom')", name="ck_commute_destination_kind"),
        sa.CheckConstraint("precision IN ('postal','building','street','area','manual','unresolved')", name="ck_commute_destination_precision"),
        sa.CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="ck_commute_destination_coordinate_pair"),
        sa.CheckConstraint("latitude IS NULL OR (latitude BETWEEN 1.1 AND 1.5 AND longitude BETWEEN 103.5 AND 104.1)", name="ck_commute_destination_singapore_coordinates"),
    )
    op.create_index("uq_commute_destination_current", "commute_destinations", ["task_id", "kind"], unique=True, postgresql_where=sa.text("is_current"))
    op.create_index("ix_commute_destination_owner", "commute_destinations", ["user_id", "task_id"])

    op.create_table(
        "commute_route_cache",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("task_id", sa.UUID(), sa.ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("listing_id", sa.UUID(), sa.ForeignKey("listings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("destination_id", sa.UUID(), sa.ForeignKey("commute_destinations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("origin_geo_fact_id", sa.UUID(), sa.ForeignKey("property_geo_facts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("preference_revision", sa.Integer(), nullable=False),
        sa.Column("cache_key", sa.CHAR(64), nullable=False, unique=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_version", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("time_semantics", sa.Text(), nullable=False),
        sa.Column("travel_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("max_walk_distance_m", sa.Integer(), nullable=False),
        sa.Column("max_transfers", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("total_seconds", sa.Integer()),
        sa.Column("total_distance_meters", sa.Integer()),
        sa.Column("walking_seconds", sa.Integer()),
        sa.Column("transfers", sa.Integer()),
        sa.Column("legs", postgresql.JSONB(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.Column("request_id", sa.Text()),
        sa.Column("queried_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purge_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stale", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("failure_code", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("mode IN ('walk','transit')", name="ck_commute_route_mode"),
        sa.CheckConstraint("time_semantics IN ('depart_at','arrive_by')", name="ck_commute_route_time_semantics"),
        sa.CheckConstraint("status IN ('available','unavailable','failed','stale')", name="ck_commute_route_status"),
        sa.CheckConstraint("max_walk_distance_m BETWEEN 100 AND 5000", name="ck_commute_route_walk_limit"),
        sa.CheckConstraint("max_transfers BETWEEN 0 AND 5", name="ck_commute_route_transfer_limit"),
    )
    op.create_index("ix_commute_route_owner", "commute_route_cache", ["user_id", "task_id", "listing_id"])
    op.create_index("ix_commute_route_freshness", "commute_route_cache", ["stale", "expires_at"])

    op.create_table(
        "route_provider_health",
        sa.Column("provider", sa.Text(), primary_key=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("circuit_open_until", sa.DateTime(timezone=True)),
        sa.Column("last_error_code", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("consecutive_failures >= 0", name="ck_route_provider_failures"),
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION invalidate_commute_routes_for_geo_change()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          UPDATE commute_route_cache SET stale = true, status = 'stale'
          WHERE listing_id IN (
            SELECT listing.id FROM listings listing
            JOIN units unit ON unit.id = listing.unit_id
            WHERE unit.property_id = NEW.property_id
          ) AND origin_geo_fact_id IS DISTINCT FROM NEW.id;
          RETURN NEW;
        END;
        $$
        """
    )
    op.execute("CREATE TRIGGER commute_origin_geo_changed AFTER INSERT ON property_geo_facts FOR EACH ROW WHEN (NEW.is_current) EXECUTE FUNCTION invalidate_commute_routes_for_geo_change()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS commute_origin_geo_changed ON property_geo_facts")
    op.execute("DROP FUNCTION IF EXISTS invalidate_commute_routes_for_geo_change()")
    op.drop_table("route_provider_health")
    op.drop_table("commute_route_cache")
    op.drop_table("commute_destinations")
