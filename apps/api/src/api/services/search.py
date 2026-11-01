from __future__ import annotations

import base64
import hashlib
import json
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, func, or_, select, text
from sqlalchemy.orm import Session

from api.config import settings
from api.domain.location_catalog import AREA_CATALOG
from api.domain.normalization import FieldStatus
from api.domain.rental_decision import (
    AdvertisedPriceField,
    CandidateAssessmentContext,
    NormalizedSourcePrice,
    RentalDecision,
    assess_candidate,
    assessment_input,
    source_filter_criteria,
)
from api.domain.rental_user_choices import user_choice_projection_scope
from api.domain.room_offer import provisional_private_candidate
from api.domain.screening import (
    SUPPORTED_RULES,
    CriterionKind,
    CriterionType,
    DecisionStatus,
    HardOutcome,
    ListingSnapshot,
    ScreeningCriterion,
    ScreeningEvidence,
    ScreenListingRequest,
    evaluate_listing_screening,
)
from api.domain.search import (
    SEARCH_SCORE_VERSION,
    CandidateEligibility,
    ListingSearchRequest,
    ListingSearchResult,
    SearchFailureSummary,
    SearchListing,
    SearchLocationResolution,
    SearchMedia,
    SearchProjectionMetadata,
    SearchReason,
    SearchScreening,
)
from api.enrichment.geo_evidence import precise_geo_predicate
from api.persistence.models import (
    Listing,
    ListingMedia,
    ListingSearchDocument,
    PropertyGeoFact,
    Unit,
)
from api.services.rental_candidate_evidence import (
    advertised_snapshot,
    advisor_rank_key,
    load_candidate_evidence,
    two_person_room_policy,
)
from api.services.search_locality import (
    candidate_location_texts,
    default_locality,
    locality_match,
    precise_locations,
    text_matches,
)

PROJECTION_VERSION = "m05-v1"
CORE_FACT_FIELDS = (
    "monthly_rent_sgd",
    "bedrooms",
    "bathrooms",
    "floor_area_sqft",
    "furnished_status",
    "availability_date",
    "max_occupants",
    "property_type",
)


class SearchCursorError(ValueError):
    pass


class SearchCursorStaleError(SearchCursorError):
    pass


AMBIGUOUS_LOCATION_TERMS = {
    "central",
    "中部",
    "north",
    "北部",
    "east",
    "东部",
    "west",
    "西部",
}


@dataclass(frozen=True)
class _RankedCandidate:
    document: ListingSearchDocument
    screening: Any
    eligibility: CandidateEligibility
    score: Decimal
    match_reasons: tuple[SearchReason, ...]
    missing_fields: tuple[str, ...]
    diversity_group: str
    assessment: RentalDecision | None = None


def _normalized_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def resolve_search_locations(values: tuple[str, ...]) -> SearchLocationResolution:
    requested = tuple(value.strip() for value in values if value.strip())
    if not requested:
        return SearchLocationResolution(status="not_requested")
    canonical: list[str] = []
    terms: list[str] = []
    text_terms: list[str] = []
    for raw in requested:
        normalized = _normalized_text(raw)
        if normalized in AMBIGUOUS_LOCATION_TERMS:
            return SearchLocationResolution(
                status="ambiguous",
                requested=requested,
                explanation=f"{raw!r} names more than one Singapore search area",
            )
        # Exact catalog identity is stronger than a broad exploratory hint.
        # Otherwise Jurong East's own name also matches the IBP search alias
        # and makes a valid explicit residential union falsely ambiguous.
        from api.domain.location_catalog import registered_area
        exact = registered_area(raw)
        matches = [exact] if exact is not None else [
            area
            for area in AREA_CATALOG
            if any(alias in normalized for alias in (*area.aliases, *area.search_aliases))
        ]
        keys = tuple(dict.fromkeys(area.key for area in matches))
        if len(keys) > 1:
            return SearchLocationResolution(
                status="ambiguous",
                requested=requested,
                canonical_areas=keys,
                explanation=f"{raw!r} resolves to multiple configured areas",
            )
        if matches:
            canonical.append(matches[0].key)
            terms.extend(matches[0].search_terms)
        elif len(normalized) >= 3:
            text_terms.append(normalized)
        else:
            return SearchLocationResolution(
                status="ambiguous",
                requested=requested,
                explanation=f"{raw!r} is too short for a safe address match",
            )
    return SearchLocationResolution(
        status="resolved" if canonical else "text_address",
        requested=requested,
        canonical_areas=tuple(dict.fromkeys(canonical)),
        search_terms=tuple(dict.fromkeys((*terms, *text_terms))),
        explanation=(
            "Matched against the controlled Singapore area catalog and normalized approved address facts."
            if canonical
            else "Matched as an explicit normalized address fragment; no area was inferred."
        ),
    )


def _location_terms(values: tuple[str, ...]) -> tuple[str, ...]:
    """Compatibility wrapper retained for existing API contracts."""
    return resolve_search_locations(values).search_terms


def _postgis_schema(session: Session) -> str:
    """Resolve PostGIS across vanilla PostgreSQL and Supabase layouts."""
    schema = session.scalar(
        text(
            """
            SELECT namespace.nspname
            FROM pg_extension extension
            JOIN pg_namespace namespace ON namespace.oid = extension.extnamespace
            WHERE extension.extname = 'postgis'
            """
        )
    )
    if not isinstance(schema, str) or not schema:
        raise RuntimeError("PostGIS extension is unavailable")
    return session.get_bind().dialect.identifier_preparer.quote(schema)


def _status_expression(field: str):
    return func.coalesce(
        ListingSearchDocument.field_statuses[field]["status"].as_string(), "MISSING"
    )


def _criterion_comparison(criterion: ScreeningCriterion):
    column_by_type = {
        CriterionType.MAX_MONTHLY_RENT_SGD: ListingSearchDocument.monthly_rent_sgd,
        CriterionType.MIN_BEDROOMS: ListingSearchDocument.bedrooms,
        CriterionType.MIN_BATHROOMS: ListingSearchDocument.bathrooms,
        CriterionType.MIN_FLOOR_AREA_SQFT: ListingSearchDocument.floor_area_sqft,
        CriterionType.ACCEPTED_FURNISHED_STATUSES: ListingSearchDocument.furnished_status,
        CriterionType.LATEST_AVAILABILITY_DATE: ListingSearchDocument.availability_date,
        CriterionType.MIN_MAX_OCCUPANTS: ListingSearchDocument.max_occupants,
        CriterionType.ACCEPTED_PROPERTY_TYPES: ListingSearchDocument.property_type,
    }
    column = column_by_type.get(criterion.type)
    if column is None:
        return None
    if criterion.type == CriterionType.MAX_MONTHLY_RENT_SGD:
        return column <= criterion.target
    if criterion.type in {
        CriterionType.MIN_BEDROOMS,
        CriterionType.MIN_BATHROOMS,
        CriterionType.MIN_FLOOR_AREA_SQFT,
        CriterionType.MIN_MAX_OCCUPANTS,
    }:
        return column >= criterion.target
    if criterion.type in {
        CriterionType.ACCEPTED_FURNISHED_STATUSES,
        CriterionType.ACCEPTED_PROPERTY_TYPES,
    }:
        return column.in_(tuple(criterion.target))
    return column <= criterion.target


def _base_statement(
    session: Session,
    request: ListingSearchRequest,
    resolution: SearchLocationResolution,
) -> Select[tuple[ListingSearchDocument]]:
    statement = select(ListingSearchDocument).where(
        ListingSearchDocument.publication_status == "published",
        ListingSearchDocument.lifecycle_status == "active",
    )
    if settings.ADVISOR_EXCLUDED_SOURCE_IDS:
        from uuid import UUID

        excluded = tuple(
            UUID(x.strip())
            for x in settings.ADVISOR_EXCLUDED_SOURCE_IDS.split(",")
            if x.strip()
        )
        statement = statement.where(ListingSearchDocument.source_id.not_in(excluded))
    if request.rental_mode:
        expected = "room" if request.rental_mode == "shared" else "whole_unit"
        statement = statement.where(ListingSearchDocument.listing_type == expected)
    if request.require_media:
        statement = statement.where(ListingSearchDocument.has_media.is_(True))
    if resolution.status == "ambiguous":
        return statement.where(False)
    if resolution.search_terms and not request.advisor_policy:
        predicates = []
        for term in resolution.search_terms:
            escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            predicates.append(
                ListingSearchDocument.normalized_address.ilike(
                    f"%{escaped}%", escape="\\"
                )
            )
        statement = statement.where(or_(*predicates))
    if request.geo_circle is not None:
        postgis_schema = _postgis_schema(session)
        statement = statement.where(
            select(PropertyGeoFact.id)
            .join(Unit, Unit.property_id == PropertyGeoFact.property_id)
            .join(Listing, Listing.unit_id == Unit.id)
            .where(
                Listing.id == ListingSearchDocument.listing_id,
                precise_geo_predicate(),
                text(f"{postgis_schema}.ST_DWithin({postgis_schema}.ST_SetSRID({postgis_schema}.ST_MakePoint(property_geo_facts.longitude,property_geo_facts.latitude),4326)::{postgis_schema}.geography, {postgis_schema}.ST_SetSRID({postgis_schema}.ST_MakePoint(:geo_longitude,:geo_latitude),4326)::{postgis_schema}.geography,:geo_radius_m)"),
            ).exists()
        ).params(geo_longitude=request.geo_circle.longitude, geo_latitude=request.geo_circle.latitude, geo_radius_m=request.geo_circle.radius_m)
    return statement


def _projection_snapshot(document: ListingSearchDocument, facts=None) -> ListingSnapshot:
    values = {
        "monthly_rent_sgd": document.monthly_rent_sgd,
        "bedrooms": document.bedrooms,
        "bathrooms": document.bathrooms,
        "floor_area_sqft": document.floor_area_sqft,
        "furnished_status": document.furnished_status,
        "availability_date": document.availability_date,
        "max_occupants": document.max_occupants,
        "landlord_resident": document.landlord_resident,
        "private_bathroom": document.private_bathroom,
        "utilities_included": document.utilities_included,
        "cooking_allowed": document.cooking_allowed,
        "two_occupants_allowed": document.two_occupants_allowed,
        "two_occupant_rent_sgd": document.two_occupant_rent_sgd,
        "property_type": document.property_type,
    }
    evidence: dict[str, ScreeningEvidence] = {}
    for field, value in values.items():
        raw = document.field_statuses.get(field)
        try:
            status = FieldStatus(raw.get("status")) if isinstance(raw, dict) else None
        except ValueError:
            status = None
        if status is not None:
            rule_id = raw.get("rule_id")
        else:
            status = FieldStatus.PRESENT if value is not None else FieldStatus.MISSING
            rule_id = None
        evidence[field] = ScreeningEvidence(
            field=field,
            normalized_value=value if status == FieldStatus.PRESENT else None,
            field_status=status,
            normalization_provenance_reference=(
                rule_id
                if isinstance(rule_id, str) and rule_id
                else f"search.projection.{field}.v1"
            ),
        )
    snapshot = ListingSnapshot(
        listing_id=document.listing_id,
        observation_id=document.observation_id,
        evidence=evidence,
    )
    return advertised_snapshot(snapshot, facts, document.listing_type) if facts is not None else snapshot


def _party_monthly_price(document, request, evidence, two_person_search, *, assessment=None):
    """Raw browsing data is not a current-party comparison authority."""
    if not request.advisor_policy:
        return document.monthly_rent_sgd
    price = getattr(assessment, 'qualified_monthly_price', None)
    if price:
        return price.amount
    if (assessment is not None and assessment.assessment_context is not None
            and assessment.assessment_context.scope == "source_browse"
            and evidence is not None and evidence.monthly_status == "verified"):
        from api.domain.rental_decision import source_snapshot
        source = source_snapshot(assessment_input(document).model_copy(update={"advisor_evidence": evidence}))
        field = "two_occupant_rent_sgd" if two_person_search else "monthly_rent_sgd"
        fact = source.evidence[field]
        return fact.normalized_value if fact.field_status == FieldStatus.PRESENT else None
    return None


def _score_candidate(screening: Any, missing_fields: tuple[str, ...]) -> Decimal:
    hard = (
        Decimal(50)
        if screening.overall_hard_outcome
        in {HardOutcome.HARD_PASS, HardOutcome.NO_HARD_CRITERIA}
        else Decimal(35)
    )
    decision_values = {
        DecisionStatus.HARD_PASS: Decimal(1),
        DecisionStatus.SOFT_MATCH: Decimal(1),
        DecisionStatus.UNKNOWN: Decimal("0.25"),
        DecisionStatus.UNSUPPORTED: Decimal(0),
        DecisionStatus.SOFT_MISS: Decimal(0),
        DecisionStatus.HARD_FAIL: Decimal(0),
    }
    criteria = (
        sum((decision_values[item.status] for item in screening.decisions), Decimal())
        / Decimal(len(screening.decisions))
        if screening.decisions
        else Decimal("0.5")
    )
    completeness = Decimal(len(CORE_FACT_FIELDS) - len(missing_fields)) / Decimal(
        len(CORE_FACT_FIELDS)
    )
    return (hard + criteria * Decimal(35) + completeness * Decimal(15)).quantize(
        Decimal("0.01")
    )


def _diversity_group(document: ListingSearchDocument, assessment=None) -> str:
    area = (document.normalized_address or "unknown").split(",", 1)[0].strip()
    if not area:
        area = "unknown"
    price = document.monthly_rent_sgd if assessment is None else (
        assessment.qualified_monthly_price.amount if assessment.qualified_monthly_price else None)
    rent_band = "unknown" if price is None else str(int(price // Decimal(500)) * 500)
    return f"{area}|{rent_band}"


def _rank_key(item: _RankedCandidate) -> tuple[Any, ...]:
    from api.services.comparison_deadline import work_checkpoint
    work_checkpoint()
    price = (item.document.monthly_rent_sgd if item.assessment is None else
        item.assessment.qualified_monthly_price.amount if item.assessment.qualified_monthly_price else None)
    return (
        0 if item.eligibility == CandidateEligibility.ELIGIBLE else 1,
        -item.score,
        price is None,
        price or Decimal(),
        -(item.document.published_at.timestamp() if item.document.published_at else 0),
        str(item.document.listing_id),
    )


def _diversified_order(items: list[_RankedCandidate]) -> list[_RankedCandidate]:
    remaining = sorted(items, key=_rank_key)
    selected: list[_RankedCandidate] = []
    seen_groups: set[str] = set()
    while remaining:
        best_index = min(
            range(len(remaining)),
            key=lambda index: (
                _rank_key(remaining[index])[0],
                -(
                    remaining[index].score
                    + (
                        Decimal(2)
                        if remaining[index].diversity_group not in seen_groups
                        else Decimal()
                    )
                ),
                *_rank_key(remaining[index])[2:],
            ),
        )
        item = remaining.pop(best_index)
        selected.append(item)
        seen_groups.add(item.diversity_group)
    return selected


def _request_fingerprint(request: ListingSearchRequest) -> str:
    payload = request.model_dump(mode="json", exclude={"cursor", "limit"})
    payload["score_version"] = SEARCH_SCORE_VERSION
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _encode_cursor(*, offset: int, catalog_revision: str, fingerprint: str) -> str:
    payload = json.dumps(
        {
            "v": 1,
            "offset": offset,
            "catalog": catalog_revision,
            "request": fingerprint,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def _decode_cursor(
    value: str | None, *, catalog_revision: str, fingerprint: str
) -> int:
    if not value:
        return 0
    try:
        padding = "=" * (-len(value) % 4)
        payload = json.loads(base64.urlsafe_b64decode(value + padding))
        if payload.get("v") != 1 or payload.get("request") != fingerprint:
            raise SearchCursorError("cursor does not belong to this search request")
        if payload.get("catalog") != catalog_revision:
            raise SearchCursorStaleError("search facts changed; restart pagination")
        offset = int(payload["offset"])
        if offset < 0:
            raise ValueError
        return offset
    except SearchCursorError:
        raise
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise SearchCursorError("invalid search cursor") from error


def _projection_metadata(session: Session) -> SearchProjectionMetadata:
    measured_at = datetime.now(UTC)
    count, lag_seconds, digest = session.execute(
        text("""
        SELECT count(*), max(extract(epoch FROM source_updated_at - projected_at)),
               md5(coalesce(string_agg(md5(to_jsonb(d)::text), '' ORDER BY listing_id), 'empty'))
        FROM listing_search_documents AS d
    """)
    ).one()
    return SearchProjectionMetadata(
        projection_version=PROJECTION_VERSION,
        document_count=int(count or 0),
        catalog_revision=f"catalog-v2:{int(count or 0)}:{digest}",
        max_projection_lag_ms=max(0, int(Decimal(str(lag_seconds or 0)) * 1000)),
        measured_at=measured_at,
    )


def rebuild_search_projection(session: Session) -> int:
    return int(session.scalar(text("SELECT rebuild_listing_search_documents()")) or 0)


def _media_for(
    session: Session, listing_ids: list[Any]
) -> dict[Any, list[SearchMedia]]:
    media_by_listing: dict[Any, list[SearchMedia]] = {}
    if not listing_ids:
        return media_by_listing
    assets = session.scalars(
        select(ListingMedia)
        .where(ListingMedia.listing_id.in_(listing_ids))
        .order_by(ListingMedia.position, ListingMedia.created_at, ListingMedia.id)
    ).all()
    for asset in assets:
        from api.services.comparison_deadline import work_checkpoint
        work_checkpoint()
        media_type = asset.media_type or (
            "video" if asset.content_type.startswith("video/") else "image"
        )
        media_by_listing.setdefault(asset.listing_id, []).append(
            SearchMedia(
                media_type=media_type,
                media_id=asset.id,
                url=None,
                media_scope=asset.media_scope,
                source_url=asset.source_url,
            )
        )
    return media_by_listing


def _deadline_items(items):
    from api.services.comparison_deadline import work_checkpoint
    for item in items:
        work_checkpoint()
        yield item


def _deadline_advisor_rank(*args):
    from api.services.comparison_deadline import work_checkpoint
    work_checkpoint()
    return advisor_rank_key(*args)


@user_choice_projection_scope()
def search_listings(
    session: Session, request: ListingSearchRequest, *, excluded_listing_ids: tuple[UUID, ...] = (), locality=None, locality_diagnostics=None, default_private_rooms=False,
    only_listing_ids: tuple[UUID, ...] | None = None,
    _all_candidates: bool = False,
    assessment_context: CandidateAssessmentContext | None = None,
) -> ListingSearchResult:
    from api.services.comparison_deadline import work_checkpoint
    work_checkpoint()
    # Internal owned-adviser reads already need the complete screened pool.
    # Compile it once instead of rerunning every SQL/evidence/ranking step for
    # each public-sized page. This flag is not a public request field.
    if _all_candidates and request.cursor is not None:
        raise SearchCursorError("full-pool compilation cannot start from a page cursor")
    projection = _projection_metadata(session)
    resolution = resolve_search_locations(request.locations)
    soft_resolutions = tuple(
        resolve_search_locations((value,)) for value in request.soft_locations
    )
    soft_terms = tuple(
        dict.fromkeys(
            term
            for item in soft_resolutions
            if item.status != "ambiguous"
            for term in item.search_terms
        )
    )
    locality = locality or (default_locality(request) if request.advisor_policy else None)
    fingerprint = _request_fingerprint(request)
    if default_private_rooms:
        fingerprint += ":provisional-private-room-v1"
    if locality is not None:
        fingerprint = hashlib.sha256((fingerprint + repr(locality)).encode()).hexdigest()
    if excluded_listing_ids:
        fingerprint = hashlib.sha256((fingerprint + ":" + ",".join(sorted(str(v) for v in excluded_listing_ids))).encode()).hexdigest()
    if only_listing_ids is not None:
        fingerprint = hashlib.sha256((fingerprint + ':owned-subset:' + ','.join(sorted(map(str, only_listing_ids)))).encode()).hexdigest()
    offset = _decode_cursor(
        request.cursor,
        catalog_revision=projection.catalog_revision,
        fingerprint=fingerprint,
    )
    base = _base_statement(session, request, resolution)
    if only_listing_ids is not None:
        base = base.where(ListingSearchDocument.listing_id.in_(only_listing_ids))
    if excluded_listing_ids:
        base = base.where(ListingSearchDocument.listing_id.not_in(excluded_listing_ids))
    base_count = int(
        session.scalar(select(func.count()).select_from(base.subquery())) or 0
    )
    candidate_statement = base
    failure_summary: list[SearchFailureSummary] = []
    two_person_search = (
        any(
            c.type == CriterionType.MIN_MAX_OCCUPANTS and int(c.target) >= 2
            for c in request.criteria
        )
        and request.rental_mode != "whole_unit"
    )
    for criterion in request.criteria:
        if (
            criterion.kind != CriterionKind.HARD
            or criterion.type not in SUPPORTED_RULES
        ):
            continue
        # Personal qualification happens once, after exact source evidence is
        # loaded. SQL normalized-field filters are source-browse operations;
        # they cannot pre-reject a personal candidate before the producer sees
        # conflicting/unknown scope, party or permission evidence.
        if request.advisor_policy or (two_person_search and criterion.type == CriterionType.MAX_MONTHLY_RENT_SGD):
            continue
        comparison = _criterion_comparison(criterion)
        if comparison is None:
            continue
        field = SUPPORTED_RULES[criterion.type][0]
        status = _status_expression(field)
        candidate_statement = candidate_statement.where(
            or_(status != FieldStatus.PRESENT.value, comparison)
        )
        failed_count = int(
            session.scalar(
                select(func.count()).select_from(
                    base.where(
                        and_(status == FieldStatus.PRESENT.value, ~comparison)
                    ).subquery()
                )
            )
            or 0
        )
        if failed_count:
            failure_summary.append(
                SearchFailureSummary(
                    criterion_id=criterion.criterion_id,
                    criterion_type=criterion.type,
                    count=failed_count,
                )
            )
    documents = session.scalars(candidate_statement).all()
    work_checkpoint()
    facts = (
        load_candidate_evidence(session, documents) if request.advisor_policy else {}
    )
    location_texts = candidate_location_texts(session, documents) if request.advisor_policy else {}
    geo_points = precise_locations(session, documents) if locality is not None else {}
    if request.advisor_policy and resolution.search_terms:
        documents = [d for d in documents if text_matches(resolution.search_terms, location_texts[d.listing_id])
                     or (locality is not None and locality_match(locality, location_texts[d.listing_id], geo_points.get(d.listing_id)) is not None)]
    local_matches = {d.listing_id: locality_match(locality, location_texts[d.listing_id], geo_points.get(d.listing_id))
                     for d in documents} if locality is not None else {}
    if locality_diagnostics is not None:
        locality_diagnostics.update({
            "published_candidates_after_non_location_requirements": len(documents),
            "current_precise_geo": sum(d.listing_id in geo_points for d in documents),
            "without_precise_geo": len(documents) - sum(d.listing_id in geo_points for d in documents),
            "linked_local_candidates": sum(v is not None for v in local_matches.values()),
            "precise_nearby_candidates": sum(v is not None and v[0] == "DESTINATION_PRECISE_NEARBY" for v in local_matches.values()),
            "scope_is_complete_market": False,
        })
    # Reference locality is a ranking/measurement hint, NOT a residence filter.
    # Explicit hard request.locations were applied above; soft areas and commute
    # destinations must retain candidates outside their labels/default radius.
    if default_private_rooms:
        documents = [d for d in documents if provisional_private_candidate(facts[d.listing_id])]
    from api.domain.campus_references import campus_search_terms
    anchor_terms = tuple(
        term
        for anchor in request.destination_anchors
        for term in (campus_search_terms(anchor) or resolve_search_locations((anchor,)).search_terms)
    )
    all_candidates: list[_RankedCandidate] = []
    evaluated_failures: dict[str, int] = {}
    for document in documents:
        work_checkpoint()
        snapshot = _projection_snapshot(document, facts[document.listing_id] if request.advisor_policy else None)
        assessment = None
        if request.advisor_policy:
            raw = assessment_input(document).model_copy(update={
                "advisor_evidence": facts[document.listing_id],
                "canonical_owner_monthly_source": session.info.get("canonical_owner_monthly_sources", {}).get(document.listing_id),
                "advertised_price_fields": tuple(AdvertisedPriceField(field=name, amount=getattr(document, name),
                    status=str((document.field_statuses or {}).get(name, {}).get("status", "UNKNOWN")),
                    reference=f"observation:{document.observation_id}:{name}")
                    for name in ("monthly_rent_sgd", "two_occupant_rent_sgd") if getattr(document, name) is not None)})
            from api.domain.preferences import PreferenceState
            context = assessment_context or CandidateAssessmentContext(state=PreferenceState(), scope="source_browse")
            context = context.model_copy(update={"catalog_revision": projection.catalog_revision,
                "criteria": request.criteria, "requested_rental_mode": request.rental_mode,
                "residential_area_match": "pass" if (resolution.status in {"resolved", "text_address"} and text_matches(resolution.search_terms, location_texts[document.listing_id])) or any(_normalized_text(term) in _normalized_text(document.address or "") for term in soft_terms) else "fail" if soft_terms else "unknown",
                "media_present": True if request.require_media else None})
            assessment = assess_candidate(raw, context)
        screening = (assessment.screening_result if assessment is not None else evaluate_listing_screening(
            ScreenListingRequest(listing_id=document.listing_id, observation_id=document.observation_id,
                criteria=source_filter_criteria(document.listing_type, request.criteria), rule_set_version=request.rule_set_version), snapshot,
            comparison_scope="source_filter"))
        if request.advisor_policy and (facts[document.listing_id].privacy_conflict or facts[document.listing_id].multiple_addresses) and any(
            c.type == "rental.privacy" and c.target == "private_room" and c.kind == CriterionKind.HARD for c in request.criteria
        ):
            # A contradictory room/bed advertisement is not a comparable private-room quote.
            # Keep its original observation; do not fabricate a screening pass or corrected price.
            continue
        if not request.advisor_policy:
            screening = two_person_room_policy(screening, snapshot, document.listing_type, request.criteria)
        if screening.overall_hard_outcome == HardOutcome.HARD_FAIL:
            for decision in screening.decisions:
                if decision.status == DecisionStatus.HARD_FAIL:
                    evaluated_failures[decision.criterion_id] = (
                        evaluated_failures.get(decision.criterion_id, 0) + 1
                    )
            continue
        eligibility = (
            CandidateEligibility.NEEDS_CONFIRMATION
            if screening.overall_hard_outcome == HardOutcome.UNKNOWN
            else CandidateEligibility.ELIGIBLE
        )
        missing_fields = tuple(
            field
            for field in CORE_FACT_FIELDS
            if snapshot.evidence[field].field_status != FieldStatus.PRESENT
        )
        missing_fields += tuple(
            dict.fromkeys(
                item.evidence.field
                for item in screening.decisions
                if item.status in {DecisionStatus.UNKNOWN, DecisionStatus.UNSUPPORTED}
                and item.evidence.field not in missing_fields
            )
        )
        match_reasons = [
            SearchReason(
                code=item.reason_code,
                field=item.evidence.field,
                criterion_id=item.criterion_id,
                explanation=item.explanation,
            )
            for item in screening.decisions
            if item.status in {DecisionStatus.HARD_PASS, DecisionStatus.SOFT_MATCH}
        ]
        if resolution.status in {"resolved", "text_address"} and (not request.advisor_policy or text_matches(resolution.search_terms, location_texts[document.listing_id])):
            match_reasons.append(
                SearchReason(
                    code="LOCATION_MATCHED",
                    field="address",
                    explanation=resolution.explanation or "Location matched",
                )
            )
        score = _score_candidate(
            screening,
            tuple(field for field in missing_fields if field in CORE_FACT_FIELDS),
        )
        if soft_terms:
            matched = any(
                _normalized_text(term) in _normalized_text(document.address or "")
                for term in soft_terms
            )
            score = (
                score * Decimal("0.95") + (Decimal(5) if matched else Decimal(0))
            ).quantize(Decimal("0.01"))
            if matched:
                match_reasons.append(
                    SearchReason(
                        code="SOFT_LOCATION_MATCHED",
                        field="address",
                        explanation="地址符合地点软偏好；其他区域仍保留，实际通勤尚未验证。",
                    )
                )
            elif request.advisor_policy:
                match_reasons.append(
                    SearchReason(
                        code="SOFT_LOCATION_MISSED",
                        field="address",
                        explanation="地址未证实符合首选区域，作为区域备选。",
                    )
                )
        local = local_matches.get(document.listing_id)
        if local:
            match_reasons.append(SearchReason(code=local[0], field="address", explanation=local[1]))
        elif any(_normalized_text(term) in _normalized_text(document.address or "") for term in anchor_terms):
            match_reasons.append(SearchReason(code="DESTINATION_COARSE_HINT", field="address",
                explanation="目的地区域线索；实际距离和通勤尚未核实。"))
        all_candidates.append(
            _RankedCandidate(
                document=document,
                screening=screening,
                eligibility=eligibility,
                score=score,
                match_reasons=tuple(match_reasons),
                missing_fields=missing_fields,
                diversity_group=_diversity_group(document, assessment),
                assessment=assessment,
            )
        )
    candidates = [
        item
        for item in all_candidates
        if request.include_unknown or item.eligibility == CandidateEligibility.ELIGIBLE
    ]
    work_checkpoint()
    ordered = (
        sorted(
            candidates,
            key=lambda item: _deadline_advisor_rank(
                item, request, facts[item.document.listing_id]
            ),
        )
        if request.advisor_policy
        else _diversified_order(candidates)
    )
    page = ordered if _all_candidates else ordered[offset : offset + request.limit]
    work_checkpoint()
    media = _media_for(session, [item.document.listing_id for item in page])
    listings = tuple(
        SearchListing(
            listing_id=item.document.listing_id,
            observation_id=item.document.observation_id,
            is_active=True,
            is_latest_observation=True,
            title=item.document.title,
            description=item.document.description,
            source_name=item.document.source_name,
            source_url=item.document.source_url,
            address=item.document.address,
            property_type=item.document.property_type,
            media=tuple(media.get(item.document.listing_id, ())),
            rental_mode="shared"
            if item.document.listing_type == "room"
            else "whole_unit",
            fact_observed_at=facts[item.document.listing_id].observed_at
            if request.advisor_policy
            else item.document.source_updated_at,
            monthly_rent_sgd=(
                _party_monthly_price(
                    item.document,
                    request,
                    facts.get(item.document.listing_id),
                    two_person_search, assessment=item.assessment,
                )
            ),
            advertised_price_fields=tuple(
                AdvertisedPriceField(field=field, amount=getattr(item.document, field),
                    status=str((item.document.field_statuses or {}).get(field, {}).get("status", "UNKNOWN")),
                    reference=f"observation:{item.document.observation_id}:{field}")
                for field in ("monthly_rent_sgd", "two_occupant_rent_sgd")
                if getattr(item.document, field) is not None
            ),
            bedrooms=item.document.bedrooms,
            bathrooms=item.document.bathrooms,
            floor_area_sqft=item.document.floor_area_sqft,
            furnished_status=item.document.furnished_status,
            availability_date=item.document.availability_date,
            availability_text=item.document.availability_text,
            max_occupants=_projection_snapshot(item.document, facts[item.document.listing_id] if request.advisor_policy else None).evidence["max_occupants"].normalized_value,
            landlord_resident=item.document.landlord_resident,
            two_occupants_allowed=_projection_snapshot(item.document, facts[item.document.listing_id] if request.advisor_policy else None).evidence["two_occupants_allowed"].normalized_value,
            two_occupant_rent_sgd=_projection_snapshot(item.document, facts[item.document.listing_id] if request.advisor_policy else None).evidence["two_occupant_rent_sgd"].normalized_value,
            utilities_included=item.document.utilities_included,
            cooking_allowed=item.document.cooking_allowed,
            private_bathroom=item.document.private_bathroom,
            field_statuses={
                field: (
                    (
                        FieldStatus.PRESENT
                        if _party_monthly_price(
                            item.document,
                            request,
                            facts.get(item.document.listing_id),
                            two_person_search, assessment=item.assessment,
                        )
                        is not None
                        else FieldStatus.AMBIGUOUS
                    )
                    if field == "monthly_rent_sgd"
                    and (
                        request.advisor_policy
                        or (two_person_search and item.document.listing_type == "room")
                    )
                    else _projection_snapshot(item.document, facts[item.document.listing_id] if request.advisor_policy else None)
                    .evidence[field]
                    .field_status
                )
                for field in (
                    *CORE_FACT_FIELDS,
                    "landlord_resident",
                    "private_bathroom",
                    "utilities_included",
                    "cooking_allowed",
                    "two_occupants_allowed",
                    "two_occupant_rent_sgd",
                )
            },
            screening=SearchScreening(
                listing_id=item.screening.listing_id,
                observation_id=item.screening.observation_id,
                rule_set_version=item.screening.rule_set_version,
                decisions=item.screening.decisions,
                overall_hard_outcome=item.screening.overall_hard_outcome,
                soft_summary=item.screening.soft_summary.model_dump(),
                comparison_scope=item.screening.comparison_scope,
            ),
            eligibility=item.eligibility,
            deterministic_score=item.score,
            match_reasons=item.match_reasons,
            missing_fields=item.missing_fields,
            hard_failure_reasons=(),
            diversity_group=item.diversity_group,
            advisor_evidence=facts.get(item.document.listing_id),
            advisor_group=(
                "pending"
                if item.eligibility == CandidateEligibility.NEEDS_CONFIRMATION
                else "alternative"
                if advisor_rank_key(item, request)[1]
                else "primary"
            )
            if request.advisor_policy
            else None,
        ).model_copy(update={
            "canonical_owner_monthly_source": session.info.get("canonical_owner_monthly_sources", {}).get(item.document.listing_id),
            "normalized_source_prices": tuple(NormalizedSourcePrice(field=name,
                amount=getattr(item.document, name),
                status=(item.document.field_statuses or {}).get(name, {}).get("status"),
                reference=f"observation:{item.document.observation_id}:{name}")
                for name in ("monthly_rent_sgd", "two_occupant_rent_sgd")),
            "candidate_assessment": item.assessment})
        for item in _deadline_items(page)
    )
    end = offset + len(page)
    next_cursor = (
        _encode_cursor(
            offset=end,
            catalog_revision=projection.catalog_revision,
            fingerprint=fingerprint,
        )
        if end < len(ordered)
        else None
    )
    eligible_total = sum(
        item.eligibility == CandidateEligibility.ELIGIBLE for item in all_candidates
    )
    needs_confirmation_total = sum(
        item.eligibility == CandidateEligibility.NEEDS_CONFIRMATION
        for item in all_candidates
    )
    # Legacy projections can omit explicit field statuses. Python screening still
    # evaluates their actual facts; include these exclusions in the same totals.
    criterion_types = {c.criterion_id: c.type for c in request.criteria}
    for criterion_id, count in evaluated_failures.items():
        if not count:
            continue
        existing = next(
            (item for item in failure_summary if item.criterion_id == criterion_id),
            None,
        )
        if existing:
            existing.count += count
        else:
            failure_summary.append(
                SearchFailureSummary(
                    criterion_id=criterion_id,
                    criterion_type=criterion_types.get(
                        criterion_id, "two_occupants_allowed"
                    ),
                    count=count,
                )
            )
    work_checkpoint()
    return ListingSearchResult(
        rule_set_version=request.rule_set_version,
        total=len(ordered),
        listings=listings,
        eligible_total=eligible_total,
        needs_confirmation_total=needs_confirmation_total,
        rejected_total=max(0, base_count - len(all_candidates)),
        hard_failure_summary=tuple(failure_summary),
        location_resolution=resolution,
        soft_location_resolutions=soft_resolutions,
        projection=projection,
        next_cursor=next_cursor,
        unavailable_dimensions=("commute", "amenities"),
    )
