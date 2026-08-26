from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from api.domain.shortlist import (
    ShortlistAddRequest,
    ShortlistItem,
    ShortlistList,
    ShortlistListing,
)
from api.persistence.models import Listing, Shortlist
from api.persistence.repositories import ShortlistRepository


class ListingNotFoundError(LookupError):
    pass


class ShortlistService:
    def __init__(self, session: Session):
        self.session = session

    def add(
        self, user_id: UUID, request: ShortlistAddRequest
    ) -> ShortlistItem:
        listing = self.session.scalar(
            select(Listing)
            .where(Listing.id == request.listing_id)
            .with_for_update()
        )
        if listing is None:
            raise ListingNotFoundError(
                f"listing {request.listing_id} does not exist"
            )
        repo = ShortlistRepository(self.session)
        entry = repo.add(user_id=user_id, listing_id=request.listing_id)
        if not _has_loaded_listing(entry):
            entry = self.session.scalar(
                select(Shortlist)
                .options(joinedload(Shortlist.listing))
                .where(
                    Shortlist.user_id == user_id,
                    Shortlist.listing_id == request.listing_id,
                )
            )
            if entry is None:
                raise RuntimeError("shortlist entry vanished after add")
        return _to_item(entry)

    def remove(self, user_id: UUID, listing_id: UUID) -> ShortlistItem:
        listing = self.session.get(Listing, listing_id)
        is_active: bool | None = None
        if listing is not None:
            is_active = listing.status in (None, "active")
        repo = ShortlistRepository(self.session)
        repo.remove(user_id=user_id, listing_id=listing_id)
        return ShortlistItem(
            listing_id=listing_id,
            saved=False,
            is_active=is_active,
        )

    def list_for_user(self, user_id: UUID) -> ShortlistList:
        repo = ShortlistRepository(self.session)
        entries = repo.list_for_user(user_id)
        items = tuple(_to_item(entry) for entry in entries)
        return ShortlistList(items=items)


def _has_loaded_listing(entry: Shortlist) -> bool:
    return (
        hasattr(entry, "listing")
        and "listing" in entry.__dict__
    )


def _to_item(entry: Shortlist) -> ShortlistItem:
    listing = entry.listing
    is_active: bool | None = None
    listing_status = "missing"
    details = None
    if listing is not None:
        is_active = listing.status in (None, "active")
        listing_status = "active" if is_active else "inactive"
        source = getattr(listing, "source", None)
        details = ShortlistListing(
            title=getattr(listing, "title", None),
            monthly_rent_sgd=(
                float(listing.asking_rent)
                if getattr(listing, "asking_rent", None) is not None
                else None
            ),
            bedrooms=getattr(listing, "bedrooms", None),
            source_name=getattr(source, "name", None),
            source_url=getattr(listing, "source_url", None),
        )
    return ShortlistItem(
        listing_id=entry.listing_id,
        saved=True,
        is_active=is_active,
        saved_at=getattr(entry, "created_at", None),
        listing_status=listing_status,
        listing=details,
    )
