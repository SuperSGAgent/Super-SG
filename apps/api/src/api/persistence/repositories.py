import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from api.domain.listings import ListingCreate, ObservationCreate
from api.persistence.models import Listing, ListingObservation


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
        listing.asking_rent = data.asking_rent
        listing.currency = data.currency
        listing.available_from = data.available_from
        listing.status = data.status
        self.session.flush()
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
