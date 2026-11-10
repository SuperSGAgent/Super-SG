import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, foreign, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ServiceHeartbeat(Base):
    __tablename__ = "service_heartbeats"
    __table_args__ = (
        CheckConstraint(
            "status IN ('healthy','draining','degraded')",
            name="ck_service_heartbeat_status",
        ),
        Index("ix_service_heartbeat_seen", "service_name", "last_seen_at"),
    )
    service_name: Mapped[str] = mapped_column(Text, primary_key=True)
    instance_id: Mapped[str] = mapped_column(Text, primary_key=True)
    source_sha: Mapped[str] = mapped_column(CHAR(40), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="healthy")
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Property(TimestampMixin, Base):
    __tablename__ = "properties"
    __table_args__ = (
        CheckConstraint(
            "address IS NOT NULL OR postal_code IS NOT NULL",
            name="ck_properties_minimum_identity",
        ),
        CheckConstraint(
            "property_type IS NULL OR property_type IN ('condominium','apartment','hdb_block','landed','other')",
            name="ck_properties_property_type",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    property_type: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    units: Mapped[list["Unit"]] = relationship(back_populates="property")


class Unit(TimestampMixin, Base):
    __tablename__ = "units"
    __table_args__ = (Index("ix_units_property_id", "property_id"),)
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    property_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    unit_number: Mapped[str | None] = mapped_column(Text)
    floor: Mapped[str | None] = mapped_column(Text)
    bedrooms: Mapped[int | None] = mapped_column(SmallInteger)
    bathrooms: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    area_sqft: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    property: Mapped[Property] = relationship(back_populates="units")
    listings: Mapped[list["Listing"]] = relationship(back_populates="unit")


class ListingSource(TimestampMixin, Base):
    __tablename__ = "listing_sources"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('manual','property_portal','user_import','partner_feed')",
            name="ck_listing_sources_source_type",
        ),
        CheckConstraint(
            "source_type <> 'property_portal' OR platform IS NOT NULL",
            name="ck_listing_sources_portal_platform",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    listings: Mapped[list["Listing"]] = relationship(back_populates="source")


class Listing(TimestampMixin, Base):
    __tablename__ = "listings"
    __table_args__ = (
        CheckConstraint(
            "listing_type IN ('whole_unit','room')",
            name="ck_listings_listing_type",
        ),
        CheckConstraint(
            "status IS NULL OR status IN ('active','unavailable')",
            name="ck_listings_status",
        ),
        CheckConstraint(
            "asking_rent IS NULL OR asking_rent >= 0",
            name="ck_listings_asking_rent_non_negative",
        ),
        CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="ck_listings_currency"
        ),
        Index("ix_listings_unit_id", "unit_id"),
        Index("ix_listings_source_id", "source_id"),
        Index(
            "uq_listings_source_external_id",
            "source_id",
            "external_listing_id",
            unique=True,
            postgresql_where=text("external_listing_id IS NOT NULL"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    unit_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("units.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listing_sources.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    external_listing_id: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    listing_type: Mapped[str] = mapped_column(Text, nullable=False)
    listed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str | None] = mapped_column(Text)
    publication_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="published"
    )
    published_by: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    manual_locked_fields: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    asking_rent: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str | None] = mapped_column(CHAR(3))
    available_from: Mapped[date | None] = mapped_column(Date)
    unit: Mapped[Unit | None] = relationship(back_populates="listings")
    source: Mapped[ListingSource] = relationship(back_populates="listings")
    observations: Mapped[list["ListingObservation"]] = relationship(
        back_populates="listing",
        order_by=lambda: (
            ListingObservation.observed_at.desc(),
            ListingObservation.created_at.desc(),
            ListingObservation.id.desc(),
        ),
    )


class ListingObservation(Base):
    __tablename__ = "listing_observations"
    __table_args__ = (
        CheckConstraint(
            "status IS NULL OR status IN ('active','unavailable')",
            name="ck_listing_observations_status",
        ),
        CheckConstraint(
            "asking_rent IS NULL OR asking_rent >= 0",
            name="ck_listing_observations_asking_rent_non_negative",
        ),
        CheckConstraint(
            "max_occupants IS NULL OR max_occupants BETWEEN 1 AND 99",
            name="ck_listing_observations_max_occupants",
        ),
        CheckConstraint(
            "two_occupant_rent_sgd IS NULL OR two_occupant_rent_sgd > 0",
            name="ck_listing_observations_two_occupant_rent",
        ),
        CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'",
            name="ck_listing_observations_currency",
        ),
        CheckConstraint(
            "(raw_storage_path IS NULL AND raw_storage_bucket IS NULL) OR (raw_storage_path IS NOT NULL AND raw_storage_bucket IS NOT NULL AND raw_content_sha256 IS NOT NULL AND raw_content_type IS NOT NULL AND raw_byte_size IS NOT NULL)",
            name="ck_listing_observations_storage_provenance",
        ),
        CheckConstraint(
            "raw_inline_payload IS NULL OR (raw_content_sha256 IS NOT NULL AND raw_byte_size IS NOT NULL)",
            name="ck_listing_observations_inline_hash",
        ),
        CheckConstraint(
            "raw_inline_payload IS NULL OR raw_byte_size <= 262144",
            name="ck_listing_observations_inline_size",
        ),
        CheckConstraint(
            "raw_content_sha256 IS NULL OR raw_content_sha256 ~ '^[0-9a-fA-F]{64}$'",
            name="ck_listing_observations_sha256",
        ),
        CheckConstraint(
            "raw_byte_size IS NULL OR raw_byte_size >= 0",
            name="ck_listing_observations_byte_size",
        ),
        CheckConstraint(
            "raw_inline_payload IS NULL OR raw_storage_path IS NULL",
            name="ck_listing_observations_single_evidence_location",
        ),
        CheckConstraint(
            "source_provenance IS NULL OR source_provenance IN ('approved','user_provided')",
            name="ck_listing_observations_source_provenance",
        ),
        CheckConstraint(
            "(normalization_rule_set_version IS NULL AND source_provenance IS NULL AND normalization_metadata IS NULL) OR (normalization_rule_set_version IS NOT NULL AND source_provenance IS NOT NULL AND normalization_metadata IS NOT NULL)",
            name="ck_listing_observations_normalization_metadata",
        ),
        Index(
            "ix_listing_observations_listing_order",
            "listing_id",
            text("observed_at DESC"),
            text("created_at DESC"),
            text("id DESC"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    listing_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listings.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    asking_rent: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str | None] = mapped_column(CHAR(3))
    available_from: Mapped[date | None] = mapped_column(Date)
    availability_text: Mapped[str | None] = mapped_column(Text)
    max_occupants: Mapped[int | None] = mapped_column(SmallInteger)
    landlord_resident: Mapped[bool | None] = mapped_column(Boolean)
    two_occupants_allowed: Mapped[bool | None] = mapped_column(Boolean)
    two_occupant_rent_sgd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    utilities_included: Mapped[bool | None] = mapped_column(Boolean)
    cooking_allowed: Mapped[bool | None] = mapped_column(Boolean)
    private_bathroom: Mapped[bool | None] = mapped_column(Boolean)
    status: Mapped[str | None] = mapped_column(Text)
    bedrooms: Mapped[int | None] = mapped_column(SmallInteger)
    bathrooms: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    area_sqft: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    floor: Mapped[str | None] = mapped_column(Text)
    unit_number: Mapped[str | None] = mapped_column(Text)
    furnishing: Mapped[str | None] = mapped_column(Text)
    lease_term: Mapped[str | None] = mapped_column(Text)
    listing_url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    normalization_rule_set_version: Mapped[str | None] = mapped_column(Text)
    source_provenance: Mapped[str | None] = mapped_column(Text)
    normalization_metadata: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    raw_inline_payload: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    raw_storage_bucket: Mapped[str | None] = mapped_column(Text)
    raw_storage_path: Mapped[str | None] = mapped_column(Text)
    raw_content_sha256: Mapped[str | None] = mapped_column(CHAR(64))
    raw_content_type: Mapped[str | None] = mapped_column(Text)
    raw_byte_size: Mapped[int | None] = mapped_column(Integer)
    listing: Mapped[Listing] = relationship(back_populates="observations")


class ListingMedia(Base):
    __tablename__ = "listing_media"
    __table_args__ = (
        CheckConstraint(
            "media_type IN ('image','video')", name="ck_listing_media_type"
        ),
        CheckConstraint("byte_size > 0", name="ck_listing_media_size"),
        CheckConstraint(
            "media_scope IN ('unit','development')", name="ck_listing_media_scope"
        ),
        Index("ix_listing_media_listing_id", "listing_id"),
        Index("ix_listing_media_upload_session", "upload_session_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    listing_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("listings.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    upload_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    uploader_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    media_type: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column("mime_type", Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    storage_backend: Mapped[str] = mapped_column(Text, nullable=False)
    storage_bucket: Mapped[str] = mapped_column("bucket", Text, nullable=False)
    storage_path: Mapped[str] = mapped_column("object_path", Text, nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    analysis: Mapped[str | None] = mapped_column(Text)
    media_scope: Mapped[str] = mapped_column(Text, nullable=False, default="unit")
    source_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class OwnerListingSubmission(Base):
    """Committed owner publication receipt; core history is never cascaded away."""

    __tablename__ = "owner_listing_submissions"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('created','duplicate')", name="ck_owner_submission_outcome"
        ),
        CheckConstraint(
            "request_hash ~ '^[0-9a-f]{64}$' AND content_fingerprint ~ '^[0-9a-f]{64}$'",
            name="ck_owner_submission_hashes",
        ),
        Index(
            "uq_owner_submission_operation",
            "owner_user_id",
            "upload_session_id",
            unique=True,
        ),
        Index(
            "uq_owner_submission_content",
            "owner_user_id",
            "source_id",
            "fingerprint_version",
            "content_fingerprint",
            unique=True,
            postgresql_where=text("outcome = 'created'"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    owner_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    upload_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listing_sources.id", ondelete="RESTRICT"), nullable=False
    )
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    fingerprint_version: Mapped[str] = mapped_column(Text, nullable=False)
    content_fingerprint: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listings.id", ondelete="RESTRICT"), nullable=False
    )
    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listing_observations.id", ondelete="RESTRICT"), nullable=False
    )
    response_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ListingSearchDocument(Base):
    """Current, rebuildable listing facts used by renter search.

    The database also owns a generated PostGIS ``location`` column. It is
    intentionally queried through SQL functions rather than exposed as an ORM
    value so the API does not require a second geometry serialization layer.
    """

    __tablename__ = "listing_search_documents"

    listing_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listings.id", ondelete="CASCADE"), primary_key=True
    )
    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("listing_observations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_name: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    publication_status: Mapped[str] = mapped_column(Text, nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(Text, nullable=False)
    listing_type: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    property_name: Mapped[str | None] = mapped_column(Text)
    property_type: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    normalized_address: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    monthly_rent_sgd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    bedrooms: Mapped[int | None] = mapped_column(SmallInteger)
    bathrooms: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    floor_area_sqft: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    furnished_status: Mapped[str | None] = mapped_column(Text)
    availability_date: Mapped[date | None] = mapped_column(Date)
    availability_text: Mapped[str | None] = mapped_column(Text)
    max_occupants: Mapped[int | None] = mapped_column(SmallInteger)
    landlord_resident: Mapped[bool | None] = mapped_column(Boolean)
    two_occupants_allowed: Mapped[bool | None] = mapped_column(Boolean)
    two_occupant_rent_sgd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    utilities_included: Mapped[bool | None] = mapped_column(Boolean)
    cooking_allowed: Mapped[bool | None] = mapped_column(Boolean)
    private_bathroom: Mapped[bool | None] = mapped_column(Boolean)
    field_statuses: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    has_media: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    projected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    projection_version: Mapped[str] = mapped_column(Text, nullable=False)


class GeoProviderSnapshot(TimestampMixin, Base):
    __tablename__ = "geo_provider_snapshots"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    dataset_key: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_version: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    coverage: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    terms: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    checksum: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    error_code: Mapped[str | None] = mapped_column(Text)


class PlaceProviderRecord(TimestampMixin, Base):
    __tablename__ = "place_provider_records"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("geo_provider_snapshots.id", ondelete="RESTRICT"), nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    dataset_key: Mapped[str] = mapped_column(Text, nullable=False)
    provider_place_id: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_key: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    longitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    raw_attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class PlaceSnapshotFeature(Base):
    __tablename__ = "place_snapshot_features"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("geo_provider_snapshots.id", ondelete="RESTRICT"), nullable=False)
    provider_place_id: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_key: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    longitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    usable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    raw_attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class PropertyGeoFact(Base):
    __tablename__ = "property_geo_facts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    standardized_address: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    precision: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_version: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    ambiguous: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    manual_actor: Mapped[str | None] = mapped_column(Text)
    manual_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ListingAmenitySummary(TimestampMixin, Base):
    __tablename__ = "listing_amenity_summaries"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    listing_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), nullable=False, unique=True)
    property_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"), nullable=False)
    geo_fact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("property_geo_facts.id", ondelete="RESTRICT"), nullable=False)
    geo_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    place_snapshot_versions: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    radius_m: Mapped[int] = mapped_column(Integer, nullable=False)
    counts: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False)
    nearest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    covered_categories: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    unknown_categories: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    coverage_status: Mapped[str] = mapped_column(Text, nullable=False)
    straight_line_method: Mapped[str] = mapped_column(Text, nullable=False)
    walking_distance_status: Mapped[str] = mapped_column(Text, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failure_code: Mapped[str | None] = mapped_column(Text)


class CommuteDestination(Base):
    __tablename__ = "commute_destinations"
    __table_args__ = (
        UniqueConstraint("task_id", "kind", "revision", name="uq_commute_destination_revision"),
        CheckConstraint("kind IN ('school','workplace','custom')", name="ck_commute_destination_kind"),
        CheckConstraint("precision IN ('postal','building','street','area','manual','unresolved')", name="ck_commute_destination_precision"),
        CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="ck_commute_destination_coordinate_pair"),
        Index("ix_commute_destination_owner", "user_id", "task_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source_preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    standardized_address: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    precision: Mapped[str] = mapped_column(Text, nullable=False)
    ambiguous: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_version: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed_by_user: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    resolved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    purge_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CommuteRouteCache(Base):
    __tablename__ = "commute_route_cache"
    __table_args__ = (
        Index("ix_commute_route_cache_key", "cache_key"),
        CheckConstraint("mode IN ('walk','transit')", name="ck_commute_route_mode"),
        CheckConstraint("time_semantics IN ('depart_at','arrive_by')", name="ck_commute_route_time_semantics"),
        CheckConstraint("status IN ('available','unavailable','failed','stale')", name="ck_commute_route_status"),
        Index("ix_commute_route_owner", "user_id", "task_id", "listing_id"),
        Index("ix_commute_route_freshness", "stale", "expires_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(Text, nullable=False)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False)
    listing_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), nullable=False)
    destination_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commute_destinations.id", ondelete="CASCADE"), nullable=False)
    origin_geo_fact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("property_geo_facts.id", ondelete="RESTRICT"), nullable=False)
    preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    cache_key: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_version: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    time_semantics: Mapped[str] = mapped_column(Text, nullable=False)
    travel_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False)
    max_walk_distance_m: Mapped[int] = mapped_column(Integer, nullable=False)
    max_transfers: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    total_seconds: Mapped[int | None] = mapped_column(Integer)
    total_distance_meters: Mapped[int | None] = mapped_column(Integer)
    walking_seconds: Mapped[int | None] = mapped_column(Integer)
    transfers: Mapped[int | None] = mapped_column(Integer)
    legs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    request_id: Mapped[str | None] = mapped_column(Text)
    queried_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    purge_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failure_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RouteProviderHealth(TimestampMixin, Base):
    __tablename__ = "route_provider_health"
    call_budget_state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    provider: Mapped[str] = mapped_column(Text, primary_key=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    circuit_open_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(Text)


class Shortlist(TimestampMixin, Base):
    __tablename__ = "shortlists"
    __table_args__ = (
        UniqueConstraint("user_id", "listing_id", name="uq_shortlists_user_listing"),
        Index("ix_shortlists_user_id", "user_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
    )
    listing: Mapped[Listing | None] = relationship(
        primaryjoin=lambda: foreign(Shortlist.listing_id) == Listing.id,
        viewonly=True,
    )


class LLMProviderConfig(TimestampMixin, Base):
    __tablename__ = "llm_provider_configs"
    __table_args__ = (
        CheckConstraint(
            "provider_type IN ('openai','grok','openai_compatible','local')",
            name="llm_provider_type_allowed",
        ),
        Index(
            "uq_llm_provider_one_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    provider_type: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    api_key_env: Mapped[str | None] = mapped_column(Text)
    capabilities: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    pricing: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    data_egress_policy: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="configured_endpoint",
        server_default="configured_endpoint",
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by: Mapped[str] = mapped_column(Text, nullable=False)


class LLMBehaviorProfile(TimestampMixin, Base):
    __tablename__ = "llm_behavior_profiles"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_llm_behavior_name_version"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


class LLMPolicyProfile(TimestampMixin, Base):
    __tablename__ = "llm_policy_profiles"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_llm_policy_name_version"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


class AgentRelease(TimestampMixin, Base):
    __tablename__ = "agent_releases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','evaluated','staged','active','retired')",
            name="ck_agent_release_status",
        ),
        UniqueConstraint("name", "version", name="uq_agent_release_name_version"),
        Index(
            "uq_agent_release_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model_profile_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    fallback_model_profile_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB
    )
    behavior_profile_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    policy_profile_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    protocol_version: Mapped[str] = mapped_column(
        Text, nullable=False, default="agent-runtime-v1"
    )
    evaluation_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    activated_by: Mapped[str | None] = mapped_column(Text)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentReleaseAudit(Base):
    __tablename__ = "agent_release_audit"
    __table_args__ = (
        Index("ix_agent_release_audit_release", "release_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    release_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_releases.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AgentEvaluationRun(Base):
    __tablename__ = "agent_evaluation_runs"
    __table_args__ = (
        CheckConstraint("status IN ('passed','failed')", name="ck_agent_evaluation_status"),
        Index("ix_agent_evaluation_release_created", "release_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    release_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_releases.id", ondelete="RESTRICT"), nullable=False
    )
    dataset_version: Mapped[str] = mapped_column(Text, nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    threshold_version: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    failures: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AgentRollout(TimestampMixin, Base):
    __tablename__ = "agent_rollouts"
    __table_args__ = (
        CheckConstraint(
            "phase IN ('shadow','canary','production','completed','rolled_back')",
            name="ck_agent_rollout_phase",
        ),
        CheckConstraint(
            "status IN ('running','paused','completed','rolled_back')",
            name="ck_agent_rollout_status",
        ),
        CheckConstraint(
            "shadow_percent BETWEEN 0 AND 100 AND canary_percent BETWEEN 0 AND 100",
            name="ck_agent_rollout_percentages",
        ),
        CheckConstraint("minimum_samples >= 10", name="ck_agent_rollout_minimum_samples"),
        Index(
            "uq_agent_rollout_running",
            "status",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    release_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_releases.id", ondelete="RESTRICT"), nullable=False
    )
    baseline_release_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_releases.id", ondelete="RESTRICT"), nullable=False
    )
    phase: Mapped[str] = mapped_column(Text, nullable=False, default="shadow")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="running")
    authorized_task_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    shadow_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    canary_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    minimum_samples: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    source_sha: Mapped[str] = mapped_column(CHAR(40), nullable=False)
    database_revision: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    phase_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentRolloutObservation(Base):
    __tablename__ = "agent_rollout_observations"
    __table_args__ = (
        CheckConstraint("mode IN ('shadow','canary')", name="ck_agent_rollout_observation_mode"),
        Index("ix_agent_rollout_observation_rollout", "rollout_id", "created_at"),
        UniqueConstraint(
            "rollout_id",
            "workflow_run_id",
            "mode",
            name="uq_agent_rollout_observation_run_mode",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    rollout_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_rollouts.id", ondelete="CASCADE"), nullable=False
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False
    )
    release_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_releases.id", ondelete="RESTRICT"), nullable=False
    )
    model: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    structured_success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    tool_success: Mapped[bool | None] = mapped_column(Boolean)
    hard_violation: Mapped[bool | None] = mapped_column(Boolean)
    unsupported_claim: Mapped[bool | None] = mapped_column(Boolean)
    quality_evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    estimated_cost_microusd: Mapped[int | None] = mapped_column(BigInteger)
    error_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AgentRuntimeControl(TimestampMixin, Base):
    __tablename__ = "agent_runtime_controls"
    control_key: Mapped[str] = mapped_column(Text, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    monthly_token_budget: Mapped[int | None] = mapped_column(BigInteger)
    monthly_cost_microusd_budget: Mapped[int | None] = mapped_column(BigInteger)
    updated_by: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)


class AdminGovernanceAudit(Base):
    __tablename__ = "admin_governance_audit"
    __table_args__ = (Index("ix_admin_governance_audit_created", "created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UserTask(TimestampMixin, Base):
    __tablename__ = "user_tasks"
    __table_args__ = (
        CheckConstraint(
            "task_type IN ('find_home','list_property','journey','secondhand')", name="ck_user_tasks_type"
        ),
        CheckConstraint(
            "status IN ('active','completed','archived')", name="ck_user_tasks_status"
        ),
        CheckConstraint("revision >= 1", name="ck_user_tasks_revision"),
        Index("ix_user_tasks_user_activity", "user_id", "last_activity_at"),
        Index("ix_user_tasks_agent_release", "agent_release_id"),
        CheckConstraint(
            "preference_revision >= 0", name="ck_user_tasks_preference_revision"
        ),
        CheckConstraint(
            "conversation_turn_sequence >= 0",
            name="ck_user_tasks_conversation_turn_sequence",
        ),
        CheckConstraint(
            "(is_guest AND retention_expires_at IS NOT NULL) OR "
            "(NOT is_guest AND retention_expires_at IS NULL)",
            name="ck_user_tasks_guest_retention",
        ),
        Index("ix_user_tasks_guest_retention", "is_guest", "retention_expires_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[str] = mapped_column(Text, nullable=False)
    task_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    title: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    agent_release_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_releases.id", ondelete="RESTRICT"), nullable=True
    )
    agent_release_assigned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    preference_state: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    preference_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    preference_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    conversation_turn_sequence: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    is_guest: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    retention_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )


class GuestAccountClaim(Base):
    __tablename__ = "guest_account_claims"
    __table_args__ = (
        CheckConstraint(
            "guest_user_id <> account_user_id", name="ck_guest_account_claim_distinct"
        ),
        Index("ix_guest_account_claim_account_created", "account_user_id", "created_at"),
    )
    guest_user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    account_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    task_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RentalPreferenceTurn(Base):
    __tablename__ = "rental_preference_turns"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "client_message_id", name="uq_rental_preference_turn_message"
        ),
        UniqueConstraint(
            "task_id", "sequence", name="uq_rental_preference_turn_sequence"
        ),
        Index("ix_rental_preference_turn_task_created", "task_id", "created_at"),
        CheckConstraint(
            "base_preference_revision >= 0",
            name="ck_rental_preference_turn_base_revision",
        ),
        CheckConstraint(
            "resulting_preference_revision >= base_preference_revision",
            name="ck_rental_preference_turn_result_revision",
        ),
        CheckConstraint("sequence >= 1", name="ck_rental_preference_turn_sequence"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False
    )
    client_message_id: Mapped[str] = mapped_column(Text, nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    base_preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    resulting_preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    user_message: Mapped[str] = mapped_column(Text, nullable=False)
    assistant_reply: Mapped[str] = mapped_column(Text, nullable=False)
    patch: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    preference_state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    response_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    release_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_releases.id", ondelete="RESTRICT")
    )
    workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rental_workflow_runs.id", ondelete="SET NULL"), unique=True
    )
    fallback_used: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RentalRecommendationSnapshot(Base):
    __tablename__ = "rental_recommendation_snapshots"
    __table_args__ = (
        UniqueConstraint("workflow_run_id", name="uq_recommendation_snapshot_run"),
        Index("ix_recommendation_snapshot_task_revision", "task_id", "preference_revision", text("created_at DESC")),
        CheckConstraint("preference_revision >= 0", name="ck_recommendation_preference_revision"),
        CheckConstraint("status IN ('results','no_results','ambiguous')", name="ck_recommendation_status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False)
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"), nullable=False)
    preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    catalog_revision: Mapped[str] = mapped_column(Text, nullable=False)
    rule_set_version: Mapped[str] = mapped_column(Text, nullable=False)
    score_version: Mapped[str] = mapped_column(Text, nullable=False)
    request_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    response_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RentalWorkflowRun(Base):
    __tablename__ = "rental_workflow_runs"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "client_message_id", name="uq_rental_workflow_run_message"
        ),
        CheckConstraint(
            "status IN ('running','completed','failed','cancelled')",
            name="ck_rental_workflow_run_status",
        ),
        CheckConstraint(
            "phase IN ('understanding','validating','querying','clarifying','enriching','comparing','responding','completed','failed','cancelled')",
            name="ck_rental_workflow_run_phase",
        ),
        CheckConstraint("max_tool_calls >= 1", name="ck_rental_workflow_max_calls"),
        CheckConstraint(
            "tool_calls_used >= 0 AND tool_calls_used <= max_tool_calls",
            name="ck_rental_workflow_calls_used",
        ),
        CheckConstraint("time_budget_ms >= 1000", name="ck_rental_workflow_budget"),
        CheckConstraint("attempt_count >= 1", name="ck_rental_workflow_attempts"),
        CheckConstraint(
            "next_event_sequence >= 1", name="ck_rental_workflow_event_sequence"
        ),
        Index("ix_rental_workflow_task_created", "task_id", "created_at"),
        Index("ix_rental_workflow_status_lease", "status", "lease_expires_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False
    )
    client_message_id: Mapped[str] = mapped_column(Text, nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    expected_preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    resulting_preference_revision: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="running")
    phase: Mapped[str] = mapped_column(Text, nullable=False, default="understanding")
    max_tool_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_calls_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    time_budget_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    next_event_sequence: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    release_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_releases.id", ondelete="RESTRICT")
    )
    response_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    last_error_code: Mapped[str | None] = mapped_column(Text)
    last_error_retryable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RentalWorkflowEvent(Base):
    __tablename__ = "rental_workflow_events"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence", name="uq_rental_workflow_event_sequence"),
        CheckConstraint("sequence >= 1", name="ck_rental_workflow_event_sequence"),
        Index("ix_rental_workflow_event_run_created", "run_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    phase: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RentalWorkflowToolRun(Base):
    __tablename__ = "rental_workflow_tool_runs"
    __table_args__ = (
        UniqueConstraint("run_id", "idempotency_key", name="uq_workflow_tool_idempotency"),
        CheckConstraint(
            "status IN ('proposed','queued','running','retryable','succeeded','failed','cancelled','stale')",
            name="ck_rental_workflow_tool_status",
        ),
        CheckConstraint(
            "execution_mode IN ('sync','async')",
            name="ck_rental_workflow_tool_execution_mode",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_rental_workflow_tool_attempts"),
        CheckConstraint("max_attempts >= 1", name="ck_rental_workflow_tool_max_attempts"),
        CheckConstraint("timeout_ms >= 100", name="ck_rental_workflow_tool_timeout"),
        Index(
            "ix_rental_workflow_tool_queue",
            "status",
            "available_at",
            "lease_expires_at",
        ),
        Index("ix_rental_workflow_tool_run", "run_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    tool_name: Mapped[str] = mapped_column(Text, nullable=False)
    tool_version: Mapped[str] = mapped_column(Text, nullable=False)
    required_permission: Mapped[str] = mapped_column(Text, nullable=False)
    execution_mode: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    phase: Mapped[str] = mapped_column(Text, nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    expected_preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    result_preference_revision: Mapped[int | None] = mapped_column(Integer)
    timeout_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(Text)
    error_detail: Mapped[str | None] = mapped_column(Text)
    retryable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AdvisorRouteBatch(Base):
    __tablename__ = "advisor_route_batches"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(Text, nullable=False)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False)
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    catalog_revision: Mapped[str] = mapped_column(Text, nullable=False)
    destination_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commute_destinations.id", ondelete="CASCADE"), nullable=False)
    destination_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    query: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    pool: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rental_recommendation_snapshots.id", ondelete="SET NULL"))
    failure_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    purge_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AdvisorEnrichmentOutbox(Base):
    __tablename__ = "advisor_enrichment_outbox"
    __table_args__ = (CheckConstraint("(kind='route' AND batch_id IS NOT NULL AND listing_id IS NOT NULL) OR (kind IN ('geo','poi') AND batch_id IS NULL AND listing_id IS NOT NULL AND property_id IS NOT NULL AND cache_id IS NULL)", name="ck_advisor_enrichment_scope"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("advisor_route_batches.id", ondelete="CASCADE"))
    listing_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"))
    property_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"))
    identity_key: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_error_code: Mapped[str | None] = mapped_column(Text)
    cache_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("commute_route_cache.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RouteProviderCall(Base):
    __tablename__ = "route_provider_calls"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[str] = mapped_column(Text, nullable=False)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("advisor_enrichment_outbox.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(Text, nullable=False)
    reserved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    reason_code: Mapped[str | None] = mapped_column(Text)


class RenterPreferenceMemory(Base):
    __tablename__ = "renter_preference_memories"
    __table_args__ = (
        CheckConstraint("revision >= 0", name="ck_renter_memory_revision"),
    )
    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    entries: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ListingFeedbackEvent(Base):
    __tablename__ = "listing_feedback_events"
    __table_args__ = (
        UniqueConstraint("task_id", "client_request_id", name="uq_listing_feedback_request"),
        UniqueConstraint("task_id", "feedback_revision", name="uq_listing_feedback_revision"),
        CheckConstraint("action IN ('reject','restore','explain','like','unlike')", name="ck_listing_feedback_action"),
        CheckConstraint("feedback_revision >= 1", name="ck_listing_feedback_revision"),
        Index("ix_listing_feedback_task_listing", "task_id", "listing_id", text("feedback_revision DESC")),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False)
    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_snapshot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    client_request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    feedback_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    is_rejected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_title: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CapabilityTaskState(Base):
    """Server-owned domain state, never merged from client UI task.state."""
    __tablename__ = "capability_task_states"
    __table_args__ = (CheckConstraint("revision >= 0", name="ck_capability_state_revision"),)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_tasks.id", ondelete="CASCADE"), primary_key=True)
    module: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class CapabilityTurn(Base):
    __tablename__ = "capability_turns"
    __table_args__ = (
        UniqueConstraint("task_id", "client_message_id", name="uq_capability_turn_message"),
        UniqueConstraint("task_id", "sequence", name="uq_capability_turn_sequence"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_tasks.id", ondelete="CASCADE"), nullable=False)
    module: Mapped[str] = mapped_column(Text, nullable=False)
    client_message_id: Mapped[str] = mapped_column(Text, nullable=False)
    request_hash: Mapped[str] = mapped_column(Text, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    user_message: Mapped[str] = mapped_column(Text, nullable=False)
    assistant_reply: Mapped[str] = mapped_column(Text, nullable=False)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SecondhandProduct(TimestampMixin, Base):
    """Private manually imported seller claims, not verified live stock."""
    __tablename__ = "secondhand_products"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "source_id", name="uq_secondhand_owner_source"),
        CheckConstraint("status IN ('active','withdrawn')", name="ck_secondhand_status"),
        CheckConstraint("version >= 1", name="ck_secondhand_version"),
        CheckConstraint("offered_quantity IS NULL OR offered_quantity > 0", name="ck_secondhand_quantity"),
        CheckConstraint("price_basis IN ('item','bundle','unknown')", name="ck_secondhand_price_basis"),
        CheckConstraint("condition IN ('new','like_new','good','fair','unknown')", name="ck_secondhand_condition"),
        CheckConstraint("category IN ('chair','desk','computer','bicycle','appliance','other')", name="ck_secondhand_category"),
        CheckConstraint("asking_price_sgd IS NULL OR asking_price_sgd >= 0", name="ck_secondhand_price"),
        Index("ix_secondhand_owner_status", "owner_user_id", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    import_hash: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    asking_price_sgd: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    price_basis: Mapped[str] = mapped_column(Text, nullable=False)
    offered_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    condition: Mapped[str] = mapped_column(Text, nullable=False)
    collection_area: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_quote: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ListingEvidenceProjection(Base):
    """Rebuildable source-bound parse artifact; never a new property fact."""
    __tablename__ = "listing_evidence_projections"
    observation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("listing_observations.id", ondelete="CASCADE"), primary_key=True)
    parser_version: Mapped[str] = mapped_column(Text, nullable=False)
    input_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class OwnedProviderResult(Base):
    """Rebuildable tenant-scoped public measurement cache with bounded leases."""
    __tablename__ = "owned_provider_results"
    __table_args__ = (Index("ix_owned_provider_expiry", "owner_user_id", "expires_at"),)
    cache_key: Mapped[str] = mapped_column(CHAR(64), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
