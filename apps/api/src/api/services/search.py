from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from api.config import settings
from api.domain.screening import ScreenListingRequest, evaluate_listing_screening
from api.domain.search import (
    ListingSearchRequest,
    ListingSearchResult,
    SearchListing,
    SearchMedia,
    SearchScreening,
)
from api.persistence.models import Listing, ListingMedia, Property, Unit
from api.services.screening import _selected_snapshot

LOCATION_ALIASES = {
    "nus": ("Clementi", "Buona Vista", "West Coast"),
    "national university of singapore": ("Clementi", "Buona Vista", "West Coast"),
    "cbd": ("Raffles Place", "Marina", "Boat Quay", "Tanjong Pagar"),
    "central business district": (
        "Raffles Place",
        "Marina",
        "Boat Quay",
        "Tanjong Pagar",
    ),
    "paya lebar": ("Paya Lebar", "Eunos", "Geylang"),
    "lavender": ("Lavender", "Penhas"),
    "18 penhas": ("18 Penhas", "Penhas"),
    "orchard": ("Orchard", "Tanglin", "River Valley"),
    "toa payoh": ("Toa Payoh", "大巴窑"),
    "大巴窑": ("Toa Payoh", "大巴窑"),
}


def _location_terms(values: tuple[str, ...]) -> tuple[str, ...]:
    terms: list[str] = []
    for raw in values:
        value = raw.strip()
        if not value:
            continue
        aliases = next(
            (
                items
                for key, items in LOCATION_ALIASES.items()
                if key in value.casefold()
            ),
            (value,),
        )
        terms.extend(aliases)
    return tuple(dict.fromkeys(terms))


def search_listings(
    session: Session, request: ListingSearchRequest
) -> ListingSearchResult:
    statement = (
        select(Listing)
        .options(
            joinedload(Listing.source),
            joinedload(Listing.unit).joinedload(Unit.property),
            selectinload(Listing.observations),
        )
        .where(Listing.publication_status == "published")
        .where(or_(Listing.status.is_(None), Listing.status == "active"))
        .order_by(Listing.updated_at.desc(), Listing.id)
        .limit(request.limit)
    )
    if request.rental_mode:
        expected_type = "room" if request.rental_mode == "shared" else "whole_unit"
        statement = statement.where(Listing.listing_type == expected_type)
    if request.require_media:
        statement = statement.where(
            select(ListingMedia.id)
            .where(ListingMedia.listing_id == Listing.id)
            .exists()
        )
    locations = _location_terms(request.locations)
    if locations:
        statement = (
            statement.join(Listing.unit)
            .join(Unit.property)
            .where(or_(*(Property.address.ilike(f"%{value}%") for value in locations)))
        )
    listings = session.scalars(statement).unique().all()
    media_by_listing: dict[object, list[SearchMedia]] = {}
    if listings:
        media_assets = session.scalars(
            select(ListingMedia)
            .where(ListingMedia.listing_id.in_([listing.id for listing in listings]))
            .order_by(ListingMedia.position, ListingMedia.created_at)
        ).all()
        for asset in media_assets:
            media_type = asset.media_type or (
                "video" if asset.content_type.startswith("video/") else "image"
            )
            if asset.storage_backend == "local_dev":
                media_url = f"/media/{asset.storage_path}"
            else:
                base_url = settings.ACQUISITION_STORAGE_URL.rstrip("/")
                media_url = (
                    f"{base_url}/storage/v1/object/public/"
                    f"{asset.storage_bucket}/{asset.storage_path}"
                )
            media_by_listing.setdefault(asset.listing_id, []).append(
                SearchMedia(
                    media_type=media_type,
                    url=media_url,
                    media_scope=asset.media_scope,
                    source_url=asset.source_url,
                )
            )
    results: list[SearchListing] = []
    for listing in listings:
        if not listing.observations:
            continue
        observation = listing.observations[0]
        screen_request = ScreenListingRequest(
            listing_id=listing.id,
            observation_id=observation.id,
            criteria=request.criteria,
            rule_set_version=request.rule_set_version,
        )
        snapshot = _selected_snapshot(observation)
        screening = evaluate_listing_screening(screen_request, snapshot)
        results.append(
            SearchListing(
                listing_id=listing.id,
                observation_id=observation.id,
                is_active=listing.status in (None, "active"),
                is_latest_observation=True,
                title=observation.title,
                description=observation.description,
                source_name=listing.source.name,
                source_url=observation.listing_url or listing.source_url,
                address=listing.unit.property.address if listing.unit else None,
                property_type=(
                    listing.unit.property.property_type if listing.unit else None
                ),
                media=tuple(media_by_listing.get(listing.id, ())),
                monthly_rent_sgd=observation.asking_rent,
                bedrooms=observation.bedrooms,
                bathrooms=observation.bathrooms,
                floor_area_sqft=observation.area_sqft,
                furnished_status=observation.furnishing,
                availability_date=observation.available_from,
                availability_text=observation.availability_text,
                max_occupants=observation.max_occupants,
                field_statuses={
                    field: evidence.field_status
                    for field, evidence in snapshot.evidence.items()
                },
                screening=SearchScreening(
                    listing_id=screening.listing_id,
                    observation_id=screening.observation_id,
                    rule_set_version=screening.rule_set_version,
                    decisions=screening.decisions,
                    overall_hard_outcome=screening.overall_hard_outcome,
                    soft_summary=screening.soft_summary.model_dump(),
                ),
            )
        )
    return ListingSearchResult(
        rule_set_version=request.rule_set_version,
        total=len(results),
        listings=tuple(results),
    )
