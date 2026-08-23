from typing import Any

from sqlalchemy.orm import Session

from api.domain.normalization import FieldStatus
from api.domain.screening import (
    ListingSnapshot,
    ScreeningEvidence,
    ScreeningResult,
    ScreenListingRequest,
    evaluate_listing_screening,
)
from api.persistence.models import Listing, ListingObservation

FIELD_COLUMNS = {
    "monthly_rent_sgd": "asking_rent",
    "bedrooms": "bedrooms",
    "bathrooms": "bathrooms",
    "floor_area_sqft": "area_sqft",
    "furnished_status": "furnishing",
    "availability_date": "available_from",
}


def _selected_snapshot(observation: ListingObservation) -> ListingSnapshot:
    metadata: Any = observation.normalization_metadata
    if not isinstance(metadata, dict) or not isinstance(metadata.get("fields"), dict):
        raise TypeError("selected observation has no canonical normalization metadata")
    evidence: dict[str, ScreeningEvidence] = {}
    for field, column in FIELD_COLUMNS.items():
        classification = metadata["fields"].get(field)
        if not isinstance(classification, dict):
            raise TypeError(
                f"selected observation lacks normalization metadata for {field}"
            )
        try:
            status = FieldStatus(classification["status"])
            provenance = classification["rule_id"]
        except (KeyError, ValueError) as error:
            raise ValueError(f"invalid normalization metadata for {field}") from error
        if not isinstance(provenance, str) or not provenance:
            raise ValueError(f"invalid normalization provenance for {field}")
        value = getattr(observation, column) if status == FieldStatus.PRESENT else None
        evidence[field] = ScreeningEvidence(
            field=field,
            normalized_value=value,
            field_status=status,
            normalization_provenance_reference=provenance,
        )
    return ListingSnapshot(
        listing_id=observation.listing_id,
        observation_id=observation.id,
        evidence=evidence,
    )


def screen_single_listing(
    session: Session, request: ScreenListingRequest
) -> ScreeningResult:
    """Evaluate the explicitly selected persisted observation without writing state."""
    listing = session.get(Listing, request.listing_id)
    if listing is None:
        raise ValueError("listing not found")
    observation = session.get(ListingObservation, request.observation_id)
    if observation is None or observation.listing_id != listing.id:
        raise ValueError("observation not found for requested listing")
    return evaluate_listing_screening(request, _selected_snapshot(observation))
