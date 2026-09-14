"""Add the query-ready listing projection and PostGIS search support.

Revision ID: 20260914_0024
Revises: 20260914_0023
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260914_0024"
down_revision: str | None = "20260914_0023"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def _extension_schema(extension_name: str) -> str:
    """Return the safely quoted schema that owns an installed extension."""
    connection = op.get_bind()
    schema = connection.scalar(
        sa.text(
            """
            SELECT namespace.nspname
            FROM pg_extension extension
            JOIN pg_namespace namespace ON namespace.oid = extension.extnamespace
            WHERE extension.extname = :extension_name
            """
        ),
        {"extension_name": extension_name},
    )
    if not isinstance(schema, str) or not schema:
        raise RuntimeError(f"required extension is unavailable: {extension_name}")
    return connection.dialect.identifier_preparer.quote(schema)


def upgrade() -> None:
    # PostGIS and pg_trgm are shared database capabilities. Downgrade removes
    # only Super SG objects and deliberately leaves extensions installed.
    # Fresh CI databases install into public. Supabase commonly pre-installs
    # these in `extensions`; IF NOT EXISTS preserves that existing placement.
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
    postgis_schema = _extension_schema("postgis")
    trgm_schema = _extension_schema("pg_trgm")
    op.create_table(
        "listing_search_documents",
        sa.Column(
            "listing_id",
            sa.UUID(),
            sa.ForeignKey("listings.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "observation_id",
            sa.UUID(),
            sa.ForeignKey("listing_observations.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text()),
        sa.Column("publication_status", sa.Text(), nullable=False),
        sa.Column("lifecycle_status", sa.Text(), nullable=False),
        sa.Column("listing_type", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("title", sa.Text()),
        sa.Column("description", sa.Text()),
        sa.Column("property_name", sa.Text()),
        sa.Column("property_type", sa.Text()),
        sa.Column("address", sa.Text()),
        sa.Column("normalized_address", sa.Text()),
        sa.Column("postal_code", sa.Text()),
        sa.Column("latitude", sa.Numeric(9, 6)),
        sa.Column("longitude", sa.Numeric(9, 6)),
        sa.Column("monthly_rent_sgd", sa.Numeric(12, 2)),
        sa.Column("bedrooms", sa.SmallInteger()),
        sa.Column("bathrooms", sa.Numeric(3, 1)),
        sa.Column("floor_area_sqft", sa.Numeric(10, 2)),
        sa.Column("furnished_status", sa.Text()),
        sa.Column("availability_date", sa.Date()),
        sa.Column("availability_text", sa.Text()),
        sa.Column("max_occupants", sa.SmallInteger()),
        sa.Column("field_statuses", postgresql.JSONB(), nullable=False),
        sa.Column("has_media", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "projected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "projection_version",
            sa.Text(),
            nullable=False,
            server_default="m05-v1",
        ),
        sa.CheckConstraint(
            "publication_status IN ('draft','published','archived')",
            name="ck_listing_search_publication_status",
        ),
        sa.CheckConstraint(
            "lifecycle_status IN ('active','unavailable')",
            name="ck_listing_search_lifecycle_status",
        ),
        sa.CheckConstraint(
            "listing_type IN ('whole_unit','room')",
            name="ck_listing_search_listing_type",
        ),
    )
    op.execute(
        f"""
        ALTER TABLE listing_search_documents
        ADD COLUMN location {postgis_schema}.geography(Point, 4326)
        GENERATED ALWAYS AS (
          CASE
            WHEN latitude IS NULL OR longitude IS NULL THEN NULL
            ELSE {postgis_schema}.ST_SetSRID(
              {postgis_schema}.ST_MakePoint(longitude, latitude), 4326
            )::{postgis_schema}.geography
          END
        ) STORED
        """
    )
    op.create_index(
        "ix_listing_search_visibility",
        "listing_search_documents",
        ["publication_status", "lifecycle_status", "listing_type"],
    )
    op.create_index(
        "ix_listing_search_rent",
        "listing_search_documents",
        ["monthly_rent_sgd", "listing_id"],
    )
    op.create_index(
        "ix_listing_search_occupants",
        "listing_search_documents",
        ["max_occupants", "listing_id"],
    )
    op.create_index(
        "ix_listing_search_property_type",
        "listing_search_documents",
        ["property_type", "listing_id"],
    )
    op.execute(
        "CREATE INDEX ix_listing_search_location ON listing_search_documents USING gist (location)"
    )
    op.execute(
        "CREATE INDEX ix_listing_search_address_trgm ON listing_search_documents "
        f"USING gin (normalized_address {trgm_schema}.gin_trgm_ops)"
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION refresh_listing_search_document(target_listing uuid)
        RETURNS void LANGUAGE plpgsql AS $$
        BEGIN
          INSERT INTO listing_search_documents (
            listing_id, observation_id, source_id, source_name, source_url,
            publication_status, lifecycle_status, listing_type, published_at,
            title, description, property_name, property_type, address,
            normalized_address, postal_code, latitude, longitude,
            monthly_rent_sgd, bedrooms, bathrooms, floor_area_sqft,
            furnished_status, availability_date, availability_text, max_occupants,
            field_statuses, has_media, source_updated_at, projected_at,
            projection_version
          )
          SELECT
            l.id, o.id, l.source_id, s.name,
            COALESCE(o.listing_url, l.source_url),
            l.publication_status, COALESCE(l.status, 'active'), l.listing_type,
            l.published_at, o.title, o.description, p.name, p.property_type,
            p.address,
            NULLIF(lower(regexp_replace(trim(COALESCE(p.address, '')), '\\s+', ' ', 'g')), ''),
            p.postal_code, p.latitude, p.longitude,
            o.asking_rent, o.bedrooms, o.bathrooms, o.area_sqft, o.furnishing,
            o.available_from, o.availability_text, o.max_occupants,
            COALESCE(o.normalization_metadata->'fields', '{}'::jsonb),
            EXISTS (
              SELECT 1 FROM listing_media m
              WHERE m.listing_id = l.id
            ),
            GREATEST(
              l.updated_at,
              o.observed_at,
              o.created_at,
              COALESCE(u.updated_at, '-infinity'::timestamptz),
              COALESCE(p.updated_at, '-infinity'::timestamptz),
              s.updated_at
            ),
            clock_timestamp(),
            'm05-v1'
          FROM listings l
          JOIN listing_sources s ON s.id = l.source_id
          JOIN LATERAL (
            SELECT current_observation.*
            FROM listing_observations current_observation
            WHERE current_observation.listing_id = l.id
            ORDER BY current_observation.observed_at DESC,
                     current_observation.created_at DESC,
                     current_observation.id DESC
            LIMIT 1
          ) o ON true
          LEFT JOIN units u ON u.id = l.unit_id
          LEFT JOIN properties p ON p.id = u.property_id
          WHERE l.id = target_listing
          ON CONFLICT (listing_id) DO UPDATE SET
            observation_id = EXCLUDED.observation_id,
            source_id = EXCLUDED.source_id,
            source_name = EXCLUDED.source_name,
            source_url = EXCLUDED.source_url,
            publication_status = EXCLUDED.publication_status,
            lifecycle_status = EXCLUDED.lifecycle_status,
            listing_type = EXCLUDED.listing_type,
            published_at = EXCLUDED.published_at,
            title = EXCLUDED.title,
            description = EXCLUDED.description,
            property_name = EXCLUDED.property_name,
            property_type = EXCLUDED.property_type,
            address = EXCLUDED.address,
            normalized_address = EXCLUDED.normalized_address,
            postal_code = EXCLUDED.postal_code,
            latitude = EXCLUDED.latitude,
            longitude = EXCLUDED.longitude,
            monthly_rent_sgd = EXCLUDED.monthly_rent_sgd,
            bedrooms = EXCLUDED.bedrooms,
            bathrooms = EXCLUDED.bathrooms,
            floor_area_sqft = EXCLUDED.floor_area_sqft,
            furnished_status = EXCLUDED.furnished_status,
            availability_date = EXCLUDED.availability_date,
            availability_text = EXCLUDED.availability_text,
            max_occupants = EXCLUDED.max_occupants,
            field_statuses = EXCLUDED.field_statuses,
            has_media = EXCLUDED.has_media,
            source_updated_at = EXCLUDED.source_updated_at,
            projected_at = EXCLUDED.projected_at,
            projection_version = EXCLUDED.projection_version;

          IF NOT FOUND THEN
            DELETE FROM listing_search_documents WHERE listing_id = target_listing;
          END IF;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION rebuild_listing_search_documents()
        RETURNS integer LANGUAGE plpgsql AS $$
        DECLARE item record;
        DECLARE refreshed integer := 0;
        BEGIN
          DELETE FROM listing_search_documents d
          WHERE NOT EXISTS (SELECT 1 FROM listings l WHERE l.id = d.listing_id);
          FOR item IN SELECT id FROM listings ORDER BY id LOOP
            PERFORM refresh_listing_search_document(item.id);
            refreshed := refreshed + 1;
          END LOOP;
          RETURN refreshed;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION refresh_listing_search_from_listing()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          PERFORM refresh_listing_search_document(COALESCE(NEW.id, OLD.id));
          RETURN COALESCE(NEW, OLD);
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION refresh_listing_search_from_child()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'UPDATE' AND OLD.listing_id IS DISTINCT FROM NEW.listing_id THEN
            IF OLD.listing_id IS NOT NULL THEN
              PERFORM refresh_listing_search_document(OLD.listing_id);
            END IF;
          END IF;
          PERFORM refresh_listing_search_document(COALESCE(NEW.listing_id, OLD.listing_id));
          RETURN COALESCE(NEW, OLD);
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION refresh_listing_search_from_unit()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE item record;
        BEGIN
          FOR item IN SELECT id FROM listings WHERE unit_id = COALESCE(NEW.id, OLD.id) LOOP
            PERFORM refresh_listing_search_document(item.id);
          END LOOP;
          RETURN COALESCE(NEW, OLD);
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION refresh_listing_search_from_property()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE item record;
        BEGIN
          FOR item IN
            SELECT l.id FROM listings l JOIN units u ON u.id = l.unit_id
            WHERE u.property_id = COALESCE(NEW.id, OLD.id)
          LOOP
            PERFORM refresh_listing_search_document(item.id);
          END LOOP;
          RETURN COALESCE(NEW, OLD);
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION refresh_listing_search_from_source()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE item record;
        BEGIN
          FOR item IN SELECT id FROM listings WHERE source_id = COALESCE(NEW.id, OLD.id) LOOP
            PERFORM refresh_listing_search_document(item.id);
          END LOOP;
          RETURN COALESCE(NEW, OLD);
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER listing_search_listing_changed AFTER INSERT OR UPDATE ON listings "
        "FOR EACH ROW EXECUTE FUNCTION refresh_listing_search_from_listing()"
    )
    op.execute(
        "CREATE TRIGGER listing_search_observation_changed AFTER INSERT ON listing_observations "
        "FOR EACH ROW EXECUTE FUNCTION refresh_listing_search_from_child()"
    )
    op.execute(
        "CREATE TRIGGER listing_search_media_changed AFTER INSERT OR UPDATE OR DELETE ON listing_media "
        "FOR EACH ROW EXECUTE FUNCTION refresh_listing_search_from_child()"
    )
    op.execute(
        "CREATE TRIGGER listing_search_unit_changed AFTER UPDATE ON units "
        "FOR EACH ROW EXECUTE FUNCTION refresh_listing_search_from_unit()"
    )
    op.execute(
        "CREATE TRIGGER listing_search_property_changed AFTER UPDATE ON properties "
        "FOR EACH ROW EXECUTE FUNCTION refresh_listing_search_from_property()"
    )
    op.execute(
        "CREATE TRIGGER listing_search_source_changed AFTER UPDATE ON listing_sources "
        "FOR EACH ROW EXECUTE FUNCTION refresh_listing_search_from_source()"
    )
    op.execute("SELECT rebuild_listing_search_documents()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS listing_search_source_changed ON listing_sources")
    op.execute("DROP TRIGGER IF EXISTS listing_search_property_changed ON properties")
    op.execute("DROP TRIGGER IF EXISTS listing_search_unit_changed ON units")
    op.execute("DROP TRIGGER IF EXISTS listing_search_media_changed ON listing_media")
    op.execute("DROP TRIGGER IF EXISTS listing_search_observation_changed ON listing_observations")
    op.execute("DROP TRIGGER IF EXISTS listing_search_listing_changed ON listings")
    op.execute("DROP FUNCTION IF EXISTS refresh_listing_search_from_source()")
    op.execute("DROP FUNCTION IF EXISTS refresh_listing_search_from_property()")
    op.execute("DROP FUNCTION IF EXISTS refresh_listing_search_from_unit()")
    op.execute("DROP FUNCTION IF EXISTS refresh_listing_search_from_child()")
    op.execute("DROP FUNCTION IF EXISTS refresh_listing_search_from_listing()")
    op.execute("DROP FUNCTION IF EXISTS rebuild_listing_search_documents()")
    op.execute("DROP FUNCTION IF EXISTS refresh_listing_search_document(uuid)")
    op.drop_table("listing_search_documents")
