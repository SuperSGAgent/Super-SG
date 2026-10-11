"""Metadata queries only; authorization belongs to the media service."""

from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from api.persistence.models import Listing, ListingMedia


class MediaRepository:
    def __init__(self, session: Session):
        self.session = session

    def core(self, ids: list[UUID]) -> dict:
        rows = self.session.execute(
            select(ListingMedia, Listing)
            .outerjoin(Listing, Listing.id == ListingMedia.listing_id)
            .where(ListingMedia.id.in_(ids))
        ).all()
        return {asset.id: (asset, listing) for asset, listing in rows}

    def staged(self, ids: list[UUID]) -> dict:
        if not ids:
            return {}
        rows = self.session.execute(
            text("""
            SELECT id, bucket, object_path, mime_type FROM acquisition_media
            WHERE id = ANY(CAST(:ids AS uuid[])) AND status IN ('staged','promoted')
        """),
            {"ids": [str(item) for item in ids]},
        ).mappings()
        return {row["id"]: row for row in rows}

    def add(self, asset: ListingMedia) -> None:
        self.session.add(asset)
        self.session.flush()

    def for_listings(self, ids: list[UUID]) -> dict:
        rows = self.session.scalars(
            select(ListingMedia)
            .where(ListingMedia.listing_id.in_(ids))
            .order_by(ListingMedia.position, ListingMedia.id)
        )
        result: dict = {}
        for asset in rows:
            result.setdefault(asset.listing_id, []).append(asset)
        return result
