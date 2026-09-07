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
    """Validate staged media for the canonical listing promotion transaction.

    The current core model has no independent media table.  Keep the integration seam
    here so media validation and a future existing media repository remain outside the
    acquisition module; staging state is changed by the acquisition repository only
    after this function succeeds.
    """
    ListingRepository(session).get_for_update(listing_id)
    promoted = []
    for item in media:
        if item["status"] != "staged" or not item["mime_type"].startswith("image/"):
            raise ValueError("only valid staged images can be promoted")
        promoted.append(
            {
                "source_url": item["source_url"],
                "bucket": item["bucket"],
                "object_path": item["object_path"],
                "sha256": item["sha256"],
                "byte_size": item["byte_size"],
                "mime_type": item["mime_type"],
                "position": item["position"],
            }
        )
    return promoted
