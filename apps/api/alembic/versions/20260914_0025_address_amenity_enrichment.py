"""Add versioned address facts, place snapshots, and amenity summaries.

Revision ID: 20260914_0025
Revises: 20260914_0024
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260914_0025"
down_revision: str | None = "20260914_0024"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def _extension_schema(extension_name: str) -> str:
    connection = op.get_bind()
    schema = connection.scalar(
        sa.text(
            """
            SELECT namespace.nspname
            FROM pg_extension extension
            JOIN pg_namespace namespace ON namespace.oid = extension.extnamespace
            WHERE extension.extname = :name
            """
        ),
        {"name": extension_name},
    )
    if not isinstance(schema, str) or not schema:
        raise RuntimeError(f"required extension is unavailable: {extension_name}")
    return connection.dialect.identifier_preparer.quote(schema)


def upgrade() -> None:
    postgis = _extension_schema("postgis")
    op.create_table(
        "geo_provider_snapshots",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("dataset_key", sa.Text(), nullable=False),
        sa.Column("snapshot_version", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("coverage", postgresql.JSONB(), nullable=False),
        sa.Column("terms", postgresql.JSONB(), nullable=False),
        sa.Column("checksum", sa.CHAR(64), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True)),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "provider",
            "dataset_key",
            "snapshot_version",
            name="uq_geo_snapshot_version",
        ),
        sa.CheckConstraint(
            "status IN ('complete','partial','failed')", name="ck_geo_snapshot_status"
        ),
        sa.CheckConstraint(
            "checksum ~ '^[0-9a-f]{64}$'", name="ck_geo_snapshot_checksum"
        ),
    )
    op.create_table(
        "place_provider_records",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "snapshot_id",
            sa.UUID(),
            sa.ForeignKey("geo_provider_snapshots.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("dataset_key", sa.Text(), nullable=False),
        sa.Column("provider_place_id", sa.Text(), nullable=False),
        sa.Column("canonical_key", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("latitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("longitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True)),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("raw_attributes", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "provider",
            "dataset_key",
            "provider_place_id",
            name="uq_place_provider_identity",
        ),
        sa.CheckConstraint(
            "category IN ('hawker','food_court','supermarket','mrt_entrance','bus_stop')",
            name="ck_place_category",
        ),
        sa.CheckConstraint(
            "latitude BETWEEN 1.1 AND 1.5 AND longitude BETWEEN 103.5 AND 104.1",
            name="ck_place_singapore_coordinates",
        ),
    )
    op.execute(
        f"""
        ALTER TABLE place_provider_records
        ADD COLUMN location {postgis}.geography(Point, 4326)
        GENERATED ALWAYS AS (
          {postgis}.ST_SetSRID({postgis}.ST_MakePoint(longitude, latitude), 4326)::{postgis}.geography
        ) STORED
        """
    )
    op.create_index(
        "ix_place_category_active", "place_provider_records", ["category", "active"]
    )
    op.create_index(
        "ix_place_canonical_key", "place_provider_records", ["canonical_key"]
    )
    op.execute(
        "CREATE INDEX ix_place_location ON place_provider_records USING gist (location)"
    )

    op.create_table(
        "property_geo_facts",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "property_id",
            sa.UUID(),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("standardized_address", sa.Text()),
        sa.Column("postal_code", sa.Text()),
        sa.Column("latitude", sa.Numeric(9, 6)),
        sa.Column("longitude", sa.Numeric(9, 6)),
        sa.Column("precision", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_version", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4)),
        sa.Column("ambiguous", sa.Boolean(), nullable=False),
        sa.Column("candidates", postgresql.JSONB(), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("manual_actor", sa.Text()),
        sa.Column("manual_reason", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("property_id", "revision", name="uq_property_geo_revision"),
        sa.CheckConstraint(
            "precision IN ('postal','building','street','area','manual','unresolved')",
            name="ck_property_geo_precision",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR confidence BETWEEN 0 AND 1",
            name="ck_property_geo_confidence",
        ),
        sa.CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)",
            name="ck_property_geo_coordinate_pair",
        ),
        sa.CheckConstraint(
            "latitude IS NULL OR (latitude BETWEEN 1.1 AND 1.5 AND longitude BETWEEN 103.5 AND 104.1)",
            name="ck_property_geo_singapore_coordinates",
        ),
    )
    op.create_index(
        "uq_property_geo_current",
        "property_geo_facts",
        ["property_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_index(
        "ix_property_geo_expiry", "property_geo_facts", ["is_current", "expires_at"]
    )

    op.create_table(
        "listing_amenity_summaries",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "listing_id",
            sa.UUID(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "property_id",
            sa.UUID(),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "geo_fact_id",
            sa.UUID(),
            sa.ForeignKey("property_geo_facts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("geo_revision", sa.Integer(), nullable=False),
        sa.Column("place_snapshot_versions", postgresql.JSONB(), nullable=False),
        sa.Column("radius_m", sa.Integer(), nullable=False),
        sa.Column("counts", postgresql.JSONB(), nullable=False),
        sa.Column("nearest", postgresql.JSONB(), nullable=False),
        sa.Column("covered_categories", postgresql.JSONB(), nullable=False),
        sa.Column("unknown_categories", postgresql.JSONB(), nullable=False),
        sa.Column("coverage_status", sa.Text(), nullable=False),
        sa.Column("straight_line_method", sa.Text(), nullable=False),
        sa.Column("walking_distance_status", sa.Text(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stale", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("failure_code", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("radius_m BETWEEN 100 AND 5000", name="ck_amenity_radius"),
        sa.CheckConstraint(
            "coverage_status IN ('complete','partial','unavailable','stale')",
            name="ck_amenity_coverage_status",
        ),
        sa.CheckConstraint(
            "walking_distance_status IN ('not_calculated','available','unavailable','stale')",
            name="ck_amenity_walking_status",
        ),
    )
    op.create_index(
        "ix_amenity_summary_freshness",
        "listing_amenity_summaries",
        ["stale", "expires_at"],
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION invalidate_listing_amenities_for_property()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          UPDATE listing_amenity_summaries SET
            stale = true,
            coverage_status = 'stale',
            updated_at = now()
          WHERE property_id = NEW.property_id
            AND geo_revision IS DISTINCT FROM NEW.revision;
          RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER property_geo_fact_changed AFTER INSERT ON property_geo_facts "
        "FOR EACH ROW WHEN (NEW.is_current) EXECUTE FUNCTION invalidate_listing_amenities_for_property()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS property_geo_fact_changed ON property_geo_facts")
    op.execute("DROP FUNCTION IF EXISTS invalidate_listing_amenities_for_property()")
    op.drop_table("listing_amenity_summaries")
    op.drop_table("property_geo_facts")
    op.drop_table("place_provider_records")
    op.drop_table("geo_provider_snapshots")
