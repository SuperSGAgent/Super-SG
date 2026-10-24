import uuid

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.domain.listings import ListingCreate, ObservationCreate
from api.persistence.models import (
    Listing,
    ListingObservation,
    ListingSource,
    Property,
    Shortlist,
    Unit,
)


class ListingHasObservationsError(ValueError):
    pass


class ListingRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, data: ListingCreate) -> Listing:
        listing = Listing(**data.model_dump())
        self.session.add(listing)
        self.session.flush()
        return listing

    def get_for_update(self, listing_id: uuid.UUID) -> Listing:
        listing = self.session.scalar(
            select(Listing).where(Listing.id == listing_id).with_for_update()
        )
        if listing is None:
            raise LookupError(f"listing {listing_id} does not exist")
        return listing

    def append_observation(
        self, listing: Listing, data: ObservationCreate
    ) -> ListingObservation:
        observation = ListingObservation(listing_id=listing.id, **data.model_dump())
        self.session.add(observation)
        self.session.flush()
        latest = self.session.scalar(
            select(ListingObservation)
            .where(ListingObservation.listing_id == listing.id)
            .order_by(
                ListingObservation.observed_at.desc(),
                ListingObservation.created_at.desc(),
                ListingObservation.id.desc(),
            )
            .limit(1)
        )
        if latest is None:  # pragma: no cover - insertion above guarantees a row
            raise RuntimeError("observation insert did not produce history")
        listing.asking_rent = latest.asking_rent
        listing.currency = latest.currency
        listing.available_from = latest.available_from
        listing.status = latest.status
        listing.source_url = latest.listing_url
        from api.services.evidence_projection import precompute
        self.session.flush()
        precompute(self.session, listing.id)
        return observation

    def delete(self, listing_id: uuid.UUID) -> None:
        has_observation = self.session.scalar(
            select(ListingObservation.id)
            .where(ListingObservation.listing_id == listing_id)
            .limit(1)
        )
        if has_observation is not None:
            raise ListingHasObservationsError(
                "a listing with observations cannot be deleted"
            )
        self.session.execute(delete(Listing).where(Listing.id == listing_id))

    def add_media(
        self, listing_id: uuid.UUID, media: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        """Persist approved media in the core model, idempotently by content hash."""
        self.get_for_update(listing_id)
        promoted: list[dict[str, object]] = []
        for item in media:
            if item["status"] != "staged" or not str(item["mime_type"]).startswith("image/"):
                raise ValueError("only valid staged images can be promoted")
            row = self.session.execute(
                text("""
                    INSERT INTO listing_media
                      (listing_id,source_url,bucket,object_path,sha256,byte_size,mime_type,position)
                    VALUES
                      (:listing,:source_url,:bucket,:path,:sha,:size,:mime,:position)
                    ON CONFLICT (listing_id,position) DO UPDATE SET
                      source_url=EXCLUDED.source_url,bucket=EXCLUDED.bucket,
                      object_path=EXCLUDED.object_path,sha256=EXCLUDED.sha256,
                      byte_size=EXCLUDED.byte_size,mime_type=EXCLUDED.mime_type
                    RETURNING id::text,source_url,bucket,object_path,sha256,byte_size,mime_type,position
                """),
                {
                    "listing": listing_id,
                    "source_url": item["source_url"],
                    "bucket": item["bucket"],
                    "path": item["object_path"],
                    "sha": item["sha256"],
                    "size": item["byte_size"],
                    "mime": item["mime_type"],
                    "position": item["position"],
                },
            ).mappings().one()
            promoted.append(dict(row))
        return promoted


class NormalizationRepository:
    """Persistence primitives for the transaction owned by the normalization caller."""

    def __init__(self, session: Session):
        self.session = session

    def source(self, source_id: uuid.UUID) -> ListingSource | None:
        return self.session.get(ListingSource, source_id)

    def property(self, property_id: uuid.UUID) -> Property | None:
        return self.session.get(Property, property_id)

    def unit(self, unit_id: uuid.UUID) -> Unit | None:
        return self.session.get(Unit, unit_id)

    def listing(self, listing_id: uuid.UUID) -> Listing | None:
        return self.session.scalar(
            select(Listing).where(Listing.id == listing_id).with_for_update()
        )

    def listing_by_external_id(
        self, source_id: uuid.UUID, external_listing_id: str
    ) -> Listing | None:
        return self.session.scalar(
            select(Listing)
            .where(
                Listing.source_id == source_id,
                Listing.external_listing_id == external_listing_id,
            )
            .with_for_update()
        )

    def add_property(
        self, *, name: str, address: str, property_type: str | None = None
    ) -> Property:
        entity = Property(name=name, address=address, property_type=property_type)
        self.session.add(entity)
        self.session.flush()
        return entity

    def add_unit(
        self,
        *,
        property_id: uuid.UUID,
        unit_number: str | None,
        bedrooms: int | None,
        bathrooms: object | None,
        area_sqft: object | None,
    ) -> Unit:
        entity = Unit(
            property_id=property_id,
            unit_number=unit_number,
            bedrooms=bedrooms,
            bathrooms=bathrooms,
            area_sqft=area_sqft,
        )
        self.session.add(entity)
        self.session.flush()
        return entity

    def add_listing(
        self,
        *,
        source_id: uuid.UUID,
        unit_id: uuid.UUID,
        external_listing_id: str | None,
    ) -> Listing:
        entity = Listing(
            source_id=source_id,
            unit_id=unit_id,
            external_listing_id=external_listing_id,
            listing_type="whole_unit",
        )
        self.session.add(entity)
        self.session.flush()
        return entity


class ShortlistRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, *, user_id: uuid.UUID, listing_id: uuid.UUID) -> Shortlist:
        entry = Shortlist(user_id=user_id, listing_id=listing_id)
        self.session.add(entry)
        try:
            self.session.flush()
        except IntegrityError:
            self.session.rollback()
            existing = self.session.scalar(
                select(Shortlist).where(
                    Shortlist.user_id == user_id,
                    Shortlist.listing_id == listing_id,
                )
            )
            if existing is not None:
                return existing
            raise
        return entry

    def remove(self, *, user_id: uuid.UUID, listing_id: uuid.UUID) -> None:
        self.session.execute(
            delete(Shortlist).where(
                Shortlist.user_id == user_id,
                Shortlist.listing_id == listing_id,
            )
        )

    def list_for_user(self, user_id: uuid.UUID) -> list[Shortlist]:
        return list(
            self.session.scalars(
                select(Shortlist)
                .where(Shortlist.user_id == user_id)
                .order_by(Shortlist.created_at.desc(), Shortlist.id.desc())
            )
        )
