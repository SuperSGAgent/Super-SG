"""Immutable POI snapshot features; retain legacy provider records unchanged.

Revision ID: 20261019_0038
Revises: 20261019_0037
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261019_0038"
down_revision: str | None = "20261019_0037"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    schema = connection.scalar(
        sa.text(
            "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='postgis'"
        )
    )
    if not isinstance(schema, str) or not schema:
        raise RuntimeError("PostGIS extension is unavailable")
    postgis = connection.dialect.identifier_preparer.quote(schema)
    op.create_table(
        "place_snapshot_features",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "snapshot_id",
            sa.UUID(),
            sa.ForeignKey("geo_provider_snapshots.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider_place_id", sa.Text(), nullable=False),
        sa.Column("canonical_key", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("latitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("longitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True)),
        sa.Column("usable", sa.Boolean(), nullable=False),
        sa.Column("raw_attributes", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint(
            "snapshot_id", "provider_place_id", name="uq_snapshot_feature_identity"
        ),
        sa.CheckConstraint(
            "latitude BETWEEN 1.1 AND 1.5 AND longitude BETWEEN 103.5 AND 104.1",
            name="ck_snapshot_feature_sg",
        ),
    )
    op.execute(
        f"ALTER TABLE place_snapshot_features ADD COLUMN location {postgis}.geography(Point,4326) GENERATED ALWAYS AS ({postgis}.ST_SetSRID({postgis}.ST_MakePoint(longitude,latitude),4326)::{postgis}.geography) STORED"
    )
    op.create_index(
        "ix_snapshot_feature_snapshot",
        "place_snapshot_features",
        ["snapshot_id", "usable"],
    )
    op.execute(
        "CREATE INDEX ix_snapshot_feature_location ON place_snapshot_features USING gist(location)"
    )

    op.execute("""
    CREATE FUNCTION protect_place_snapshot_features() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION 'POI snapshot features are immutable'; END; $$;
    CREATE TRIGGER tr_protect_place_snapshot_features BEFORE UPDATE OR DELETE ON place_snapshot_features
    FOR EACH ROW EXECUTE FUNCTION protect_place_snapshot_features();
    """)


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS(SELECT 1 FROM place_snapshot_features)")
    ):
        raise RuntimeError(
            "refusing to discard immutable POI evidence; export and explicitly retire it first"
        )
    op.drop_table("place_snapshot_features")
    op.execute("DROP FUNCTION protect_place_snapshot_features()")
