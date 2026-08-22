"""Create the rental listing domain foundation.

Revision ID: 20260822_0001
Revises: None
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260822_0001"
down_revision: str | None = None
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "properties",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("property_type", sa.Text()),
        sa.Column("address", sa.Text()),
        sa.Column("postal_code", sa.Text()),
        sa.Column("latitude", sa.Numeric(9, 6)),
        sa.Column("longitude", sa.Numeric(9, 6)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "address IS NOT NULL OR postal_code IS NOT NULL",
            name="ck_properties_minimum_identity",
        ),
        sa.CheckConstraint(
            "property_type IS NULL OR property_type IN ('condominium','apartment','hdb_block','landed','other')",
            name="ck_properties_property_type",
        ),
    )
    op.create_table(
        "listing_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("platform", sa.Text()),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_type IN ('manual','property_portal','user_import','partner_feed')",
            name="ck_listing_sources_source_type",
        ),
        sa.CheckConstraint(
            "source_type <> 'property_portal' OR platform IS NOT NULL",
            name="ck_listing_sources_portal_platform",
        ),
    )
    op.create_index(
        "uq_listing_sources_type_platform",
        "listing_sources",
        ["source_type", sa.text("COALESCE(platform, '')")],
        unique=True,
    )
    op.create_table(
        "units",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("property_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("unit_number", sa.Text()),
        sa.Column("floor", sa.Text()),
        sa.Column("bedrooms", sa.SmallInteger()),
        sa.Column("bathrooms", sa.Numeric(3, 1)),
        sa.Column("area_sqft", sa.Numeric(10, 2)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["property_id"], ["properties.id"], ondelete="RESTRICT", onupdate="RESTRICT"
        ),
    )
    op.create_index("ix_units_property_id", "units", ["property_id"])
    op.create_table(
        "listings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("unit_id", postgresql.UUID(as_uuid=True)),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_listing_id", sa.Text()),
        sa.Column("source_url", sa.Text()),
        sa.Column("listing_type", sa.Text(), nullable=False),
        sa.Column("listed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.Text()),
        sa.Column("asking_rent", sa.Numeric(12, 2)),
        sa.Column("currency", sa.CHAR(3)),
        sa.Column("available_from", sa.Date()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["unit_id"], ["units.id"], ondelete="RESTRICT", onupdate="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["listing_sources.id"],
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        sa.CheckConstraint(
            "listing_type = 'whole_unit'", name="ck_listings_listing_type"
        ),
        sa.CheckConstraint(
            "status IS NULL OR status IN ('active','unavailable')",
            name="ck_listings_status",
        ),
        sa.CheckConstraint(
            "asking_rent IS NULL OR asking_rent >= 0",
            name="ck_listings_asking_rent_non_negative",
        ),
        sa.CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="ck_listings_currency"
        ),
    )
    op.create_index("ix_listings_unit_id", "listings", ["unit_id"])
    op.create_index("ix_listings_source_id", "listings", ["source_id"])
    op.create_index(
        "uq_listings_source_external_id",
        "listings",
        ["source_id", "external_listing_id"],
        unique=True,
        postgresql_where=sa.text("external_listing_id IS NOT NULL"),
    )
    op.create_table(
        "listing_observations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("listing_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("asking_rent", sa.Numeric(12, 2)),
        sa.Column("currency", sa.CHAR(3)),
        sa.Column("available_from", sa.Date()),
        sa.Column("status", sa.Text()),
        sa.Column("bedrooms", sa.SmallInteger()),
        sa.Column("bathrooms", sa.Numeric(3, 1)),
        sa.Column("area_sqft", sa.Numeric(10, 2)),
        sa.Column("floor", sa.Text()),
        sa.Column("unit_number", sa.Text()),
        sa.Column("furnishing", sa.Text()),
        sa.Column("lease_term", sa.Text()),
        sa.Column("raw_inline_payload", postgresql.JSONB()),
        sa.Column("raw_storage_bucket", sa.Text()),
        sa.Column("raw_storage_path", sa.Text()),
        sa.Column("raw_content_sha256", sa.CHAR(64)),
        sa.Column("raw_content_type", sa.Text()),
        sa.Column("raw_byte_size", sa.Integer()),
        sa.ForeignKeyConstraint(
            ["listing_id"], ["listings.id"], ondelete="RESTRICT", onupdate="RESTRICT"
        ),
        sa.CheckConstraint(
            "status IS NULL OR status IN ('active','unavailable')",
            name="ck_listing_observations_status",
        ),
        sa.CheckConstraint(
            "asking_rent IS NULL OR asking_rent >= 0",
            name="ck_listing_observations_asking_rent_non_negative",
        ),
        sa.CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'",
            name="ck_listing_observations_currency",
        ),
        sa.CheckConstraint(
            "(raw_storage_path IS NULL AND raw_storage_bucket IS NULL) OR (raw_storage_path IS NOT NULL AND raw_storage_bucket IS NOT NULL AND raw_content_sha256 IS NOT NULL AND raw_content_type IS NOT NULL AND raw_byte_size IS NOT NULL)",
            name="ck_listing_observations_storage_provenance",
        ),
        sa.CheckConstraint(
            "raw_inline_payload IS NULL OR (raw_content_sha256 IS NOT NULL AND raw_byte_size IS NOT NULL)",
            name="ck_listing_observations_inline_hash",
        ),
        sa.CheckConstraint(
            "raw_inline_payload IS NULL OR raw_byte_size <= 262144",
            name="ck_listing_observations_inline_size",
        ),
        sa.CheckConstraint(
            "raw_content_sha256 IS NULL OR raw_content_sha256 ~ '^[0-9a-fA-F]{64}$'",
            name="ck_listing_observations_sha256",
        ),
        sa.CheckConstraint(
            "raw_byte_size IS NULL OR raw_byte_size >= 0",
            name="ck_listing_observations_byte_size",
        ),
        sa.CheckConstraint(
            "raw_inline_payload IS NULL OR raw_storage_path IS NULL",
            name="ck_listing_observations_single_evidence_location",
        ),
    )
    op.create_index(
        "ix_listing_observations_listing_order",
        "listing_observations",
        ["listing_id", sa.text("observed_at DESC"), sa.text("id DESC")],
    )
    op.execute(
        """
        CREATE FUNCTION prevent_listing_observation_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'listing observations are immutable';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER listing_observations_immutable
        BEFORE UPDATE OR DELETE ON listing_observations
        FOR EACH ROW EXECUTE FUNCTION prevent_listing_observation_mutation()
        """
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM listing_observations)")):
        raise RuntimeError(
            "refusing to downgrade non-empty listing observation history"
        )
    op.execute("DROP TRIGGER listing_observations_immutable ON listing_observations")
    op.execute("DROP FUNCTION prevent_listing_observation_mutation()")
    op.drop_table("listing_observations")
    op.drop_table("listings")
    op.drop_table("units")
    op.drop_table("listing_sources")
    op.drop_table("properties")
