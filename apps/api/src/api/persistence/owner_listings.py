"""PostgreSQL coordination for committed owner publication receipts."""

import hashlib
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from api.domain.owner_listing import FINGERPRINT_VERSION
from api.persistence.models import Listing, ListingMedia, OwnerListingSubmission


class OwnerListingRepository:
    def __init__(self, session: Session):
        self.session = session

    def lock(self, namespace: str, *parts: str) -> None:
        # Stable across processes, bounded to PostgreSQL's signed bigint key.
        digest = hashlib.sha256((namespace + "\0" + "\0".join(parts)).encode()).digest()
        key = int.from_bytes(digest[:8], "big", signed=True)
        self.session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})

    def receipt(
        self, owner: str, upload_session_id: UUID
    ) -> OwnerListingSubmission | None:
        return self.session.scalar(
            select(OwnerListingSubmission).where(
                OwnerListingSubmission.owner_user_id == owner,
                OwnerListingSubmission.upload_session_id == upload_session_id,
            )
        )

    def media(
        self, owner: str, upload_session_id: UUID, ids: list[UUID]
    ) -> list[ListingMedia]:
        return list(
            self.session.scalars(
                select(ListingMedia)
                .where(
                    ListingMedia.id.in_(ids),
                    ListingMedia.uploader_user_id == owner,
                    ListingMedia.upload_session_id == upload_session_id,
                )
                .order_by(ListingMedia.id)
                .with_for_update()
            )
        )

    def duplicate(
        self, owner: str, source_id: UUID, fingerprint: str
    ) -> OwnerListingSubmission | None:
        return self.session.scalar(
            select(OwnerListingSubmission).where(
                OwnerListingSubmission.owner_user_id == owner,
                OwnerListingSubmission.source_id == source_id,
                OwnerListingSubmission.fingerprint_version == FINGERPRINT_VERSION,
                OwnerListingSubmission.content_fingerprint == fingerprint,
                OwnerListingSubmission.outcome == "created",
            )
        )

    def listing(self, listing_id: UUID) -> Listing | None:
        return self.session.scalar(
            select(Listing).where(Listing.id == listing_id).with_for_update()
        )

    def media_count(self, listing_id: UUID) -> int:
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(ListingMedia)
                .where(ListingMedia.listing_id == listing_id)
            )
            or 0
        )

    def record(self, receipt: OwnerListingSubmission) -> None:
        self.session.add(receipt)
        self.session.flush()

    def attach(
        self, listing_id: UUID, assets: list[ListingMedia], ids: list[UUID]
    ) -> None:
        by_id = {asset.id: asset for asset in assets}
        for position, media_id in enumerate(ids):
            by_id[media_id].listing_id = listing_id
            by_id[media_id].position = position
        self.session.flush()
