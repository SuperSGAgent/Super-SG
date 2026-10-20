from typing import Any

from sqlalchemy.orm import Session

from api.domain.listings import ObservationCreate
from api.domain.normalization import (
    FieldStatus,
    IdentitySelection,
    NormalizeListingRequest,
    NormalizeListingResult,
    OverallOutcome,
    ValidationIssue,
    normalize_fields,
)
from api.persistence.repositories import ListingRepository, NormalizationRepository

APPROVED_SOURCE_TYPES = frozenset({"property_portal", "partner_feed"})
USER_PROVIDED_SOURCE_TYPES = frozenset({"manual", "user_import"})


def _value(normalization: Any, field: str) -> Any:
    result = normalization.fields[field]
    return result.value if result.status == FieldStatus.PRESENT else None


def _rejected(
    request: NormalizeListingRequest,
    normalization: Any,
    code: str,
    *,
    field: str | None = None,
) -> NormalizeListingResult:
    return NormalizeListingResult(
        outcome=OverallOutcome.REJECTED,
        source_id=request.source_id,
        source_provenance=request.source_provenance,
        normalization=normalization,
        identity=IdentitySelection(),
        request_issues=(ValidationIssue(code=code, field=field),),
    )


def normalize_single_listing(
    session: Session,
    request: NormalizeListingRequest,
    *,
    evidence: dict[str, Any] | None = None,
    metadata_extensions: dict[str, Any] | None = None,
) -> NormalizeListingResult:
    """Normalize and atomically stage exactly one canonical listing observation.

    The caller owns the SQLAlchemy transaction. This function never commits and performs
    all rejection checks before adding or changing canonical entities.
    """
    repository = NormalizationRepository(session)
    source = repository.source(request.source_id)
    approved_contract = (
        source is not None
        and request.source_provenance == "approved"
        and source.source_type in APPROVED_SOURCE_TYPES
    )
    normalization = normalize_fields(
        request.fields, approved_source_contract=approved_contract
    )

    if source is None:
        return _rejected(request, normalization, "SOURCE.NOT_FOUND")
    allowed_types = (
        APPROVED_SOURCE_TYPES
        if request.source_provenance == "approved"
        else USER_PROVIDED_SOURCE_TYPES
    )
    if source.source_type not in allowed_types:
        return _rejected(request, normalization, "SOURCE.UNAUTHORIZED_PROVENANCE")

    property_entity = None
    unit_entity = None
    listing_entity = None
    if request.existing_property_id is not None:
        property_entity = repository.property(request.existing_property_id)
        if property_entity is None:
            return _rejected(request, normalization, "PROPERTY.NOT_FOUND")
    if request.existing_unit_id is not None:
        unit_entity = repository.unit(request.existing_unit_id)
        if unit_entity is None:
            return _rejected(request, normalization, "UNIT.NOT_FOUND")
        if property_entity is not None and unit_entity.property_id != property_entity.id:
            return _rejected(request, normalization, "IDENTITY.UNIT_PROPERTY_MISMATCH")
        if property_entity is None:
            property_entity = repository.property(unit_entity.property_id)
    if request.existing_listing_id is not None:
        listing_entity = repository.listing(request.existing_listing_id)
        if listing_entity is None:
            return _rejected(request, normalization, "LISTING.NOT_FOUND")
    elif request.external_listing_id is not None:
        listing_entity = repository.listing_by_external_id(
            request.source_id, request.external_listing_id
        )

    if listing_entity is not None:
        if listing_entity.source_id != request.source_id:
            return _rejected(request, normalization, "IDENTITY.LISTING_SOURCE_MISMATCH")
        if (
            request.external_listing_id is not None
            and listing_entity.external_listing_id != request.external_listing_id
        ):
            return _rejected(request, normalization, "IDENTITY.EXTERNAL_ID_MISMATCH")
        if unit_entity is not None and listing_entity.unit_id != unit_entity.id:
            return _rejected(request, normalization, "IDENTITY.LISTING_UNIT_MISMATCH")
        if unit_entity is None and listing_entity.unit_id is not None:
            unit_entity = repository.unit(listing_entity.unit_id)
            if unit_entity is not None:
                listing_property = repository.property(unit_entity.property_id)
                if (
                    property_entity is not None
                    and property_entity.id != listing_property.id
                ):
                    return _rejected(
                        request, normalization, "IDENTITY.LISTING_PROPERTY_MISMATCH"
                    )
                property_entity = listing_property

    address = normalization.fields["property_address"]
    if property_entity is None and address.status != FieldStatus.PRESENT:
        code = (
            "PROPERTY_ADDRESS.REQUIRED"
            if address.status == FieldStatus.MISSING
            else "PROPERTY_ADDRESS.INVALID_REQUIRED"
        )
        return _rejected(request, normalization, code, field="property_address")

    property_decision = "existing" if property_entity is not None else "created"
    unit_decision = "existing" if unit_entity is not None else "created"
    listing_decision = "existing" if listing_entity is not None else "created"

    if property_entity is None:
        property_entity = repository.add_property(
            name=_value(normalization, "title") or address.value,
            address=address.value,
            property_type=_value(normalization, "property_type"),
        )
    elif property_entity.property_type is None and _value(normalization, "property_type"):
        property_entity.property_type = _value(normalization, "property_type")
    if unit_entity is None:
        unit_entity = repository.add_unit(
            property_id=property_entity.id,
            unit_number=_value(normalization, "unit_text"),
            bedrooms=_value(normalization, "bedrooms"),
            bathrooms=_value(normalization, "bathrooms"),
            area_sqft=_value(normalization, "floor_area_sqft"),
        )
    if listing_entity is None:
        listing_entity = repository.add_listing(
            source_id=request.source_id,
            unit_id=unit_entity.id,
            external_listing_id=request.external_listing_id,
        )
    elif listing_entity.unit_id is None:
        listing_entity.unit_id = unit_entity.id

    metadata = normalization.model_dump(mode="json")
    if metadata_extensions:
        metadata.update(metadata_extensions)
    observation = ListingRepository(session).append_observation(
        listing_entity,
        ObservationCreate(
            observed_at=request.observed_at,
            asking_rent=_value(normalization, "monthly_rent_sgd"),
            currency=(
                "SGD"
                if normalization.fields["monthly_rent_sgd"].status
                == FieldStatus.PRESENT
                else None
            ),
            available_from=_value(normalization, "availability_date"),
            availability_text=_value(normalization, "availability_text"),
            max_occupants=_value(normalization, "max_occupants"),
            landlord_resident=_value(normalization, "landlord_resident"),
            two_occupants_allowed=_value(normalization, "two_occupants_allowed"),
            two_occupant_rent_sgd=_value(normalization, "two_occupant_rent_sgd"),
            utilities_included=_value(normalization, "utilities_included"),
            cooking_allowed=_value(normalization, "cooking_allowed"),
            private_bathroom=_value(normalization, "private_bathroom"),
            bedrooms=_value(normalization, "bedrooms"),
            bathrooms=_value(normalization, "bathrooms"),
            area_sqft=_value(normalization, "floor_area_sqft"),
            unit_number=_value(normalization, "unit_text"),
            furnishing=_value(normalization, "furnished_status"),
            listing_url=_value(normalization, "listing_url"),
            title=_value(normalization, "title"),
            description=_value(normalization, "description"),
            normalization_rule_set_version=normalization.rule_set_version,
            source_provenance=request.source_provenance,
            normalization_metadata=metadata,
            **(evidence or {}),
        ),
    )
    if request.source_provenance in {"approved", "user_provided"}:
        from api.services.public_enrichment import enqueue_listing

        enqueue_listing(session, listing_entity.id)
    return NormalizeListingResult(
        outcome=OverallOutcome.RECORDED,
        source_id=request.source_id,
        source_provenance=request.source_provenance,
        observation_id=observation.id,
        normalization=normalization,
        identity=IdentitySelection(
            property_id=property_entity.id,
            unit_id=unit_entity.id,
            listing_id=listing_entity.id,
            property_decision=property_decision,
            unit_decision=unit_decision,
            listing_decision=listing_decision,
        ),
    )
