from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from api.domain.screening import ScreenListingRequest, evaluate_listing_screening
from api.domain.search import (
    ListingSearchRequest,
    ListingSearchResult,
    SearchListing,
    SearchScreening,
)
from api.persistence.models import Listing, Unit
from api.services.screening import _selected_snapshot


def search_listings(session: Session, request: ListingSearchRequest) -> ListingSearchResult:
    statement = (
        select(Listing)
        .options(
            joinedload(Listing.source),
            joinedload(Listing.unit).joinedload(Unit.property),
            selectinload(Listing.observations),
        )
        .where(or_(Listing.status.is_(None), Listing.status == "active"))
        .order_by(Listing.updated_at.desc(), Listing.id)
        .limit(request.limit)
    )
    listings = session.scalars(statement).unique().all()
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
                property_address=listing.unit.property.address,
                source_name=listing.source.name,
                source_url=observation.listing_url or listing.source_url,
                monthly_rent_sgd=observation.asking_rent,
                bedrooms=observation.bedrooms,
                bathrooms=observation.bathrooms,
                floor_area_sqft=observation.area_sqft,
                furnished_status=observation.furnishing,
                availability_date=observation.available_from,
                field_statuses={field: evidence.field_status for field, evidence in snapshot.evidence.items()},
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
