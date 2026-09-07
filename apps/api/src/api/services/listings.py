import uuid
from typing import Any

from sqlalchemy.orm import Session

from api.domain.listings import ListingCreate, ObservationCreate
from api.persistence.models import Listing, ListingObservation
from api.persistence.repositories import ListingRepository


def create_listing(
    session: Session,
    listing_data: ListingCreate,
    first_observation: ObservationCreate | None = None,
) -> Listing:
    """Create advertisement identity; optionally establish cache state atomically."""
    repository = ListingRepository(session)
    listing = repository.add(listing_data)
    if first_observation is not None:
        repository.append_observation(listing, first_observation)
    return listing


def record_listing_observation(
    session: Session, listing_id: uuid.UUID, data: ObservationCreate
) -> ListingObservation:
    """Append authoritative history and refresh its approved cache in one transaction."""
    repository = ListingRepository(session)
    listing = repository.get_for_update(listing_id)
    return repository.append_observation(listing, data)


def promote_listing_media(
    session: Session, listing_id: uuid.UUID, media: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Persist staged image metadata in the canonical media model."""
    return ListingRepository(session).add_media(listing_id, media)
