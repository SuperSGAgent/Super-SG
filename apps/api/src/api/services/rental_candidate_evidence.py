"""Batched observation reads and deterministic advisor screening."""

from __future__ import annotations

from decimal import Decimal

from api.domain.normalization import FieldStatus
from api.domain.screening import DecisionStatus as D


def advertised_snapshot(*args, **kwargs):
    """Legacy data projection; canonical implementation lives with RentalDecision."""
    from api.domain.rental_decision import _source_snapshot
    return _source_snapshot(*args, **kwargs)


def load_candidate_evidence(session, documents):
    from api.services.comparison_deadline import work_checkpoint
    work_checkpoint()
    if not documents:
        return {}
    from decimal import Decimal, InvalidOperation
    from hashlib import sha256

    from sqlalchemy import inspect, select

    from api.domain.rental_candidate_evidence import CandidateEvidence
    from api.domain.rental_decision import CanonicalOwnerMonthlySource
    from api.persistence.models import Listing, OwnerListingSubmission
    from api.services.evidence_projection import load_bundles
    bundles = load_bundles(session, documents)
    sources = {}
    # Only actual committed owner-publication receipts can establish this proof.
    receipts = session.execute(select(OwnerListingSubmission, Listing.published_by, Listing.source_id).join(
        Listing, Listing.id == OwnerListingSubmission.listing_id).where(
        OwnerListingSubmission.observation_id.in_([d.observation_id for d in documents]),
        OwnerListingSubmission.outcome == "created")).all() if inspect(session.connection()).has_table("owner_listing_submissions") else ()
    by_observation = {str(receipt.observation_id): receipt for receipt, publisher, source_id in receipts
        if publisher == receipt.owner_user_id and source_id == receipt.source_id}
    for document in documents:
        work_checkpoint()
        source = bundles[document.listing_id].get("observed_source", {})
        field = source.get("normalization_metadata", {}).get("fields", {}).get("monthly_rent_sgd", {})
        receipt = by_observation.get(str(document.observation_id))
        projected = (document.field_statuses or {}).get("monthly_rent_sgd", {})
        if (projected.get("status") != "PRESENT" or projected.get("rule_id") != field.get("rule_id")
                or receipt is None or str(receipt.listing_id) != str(document.listing_id)
                or source.get("source_provenance") != "user_provided"
                or source.get("currency") != "SGD" or field.get("status") != "PRESENT"
                or field.get("rule_id") != "monthly_rent_sgd.explicit_sgd_monthly.v1"
                or field.get("source_fields") != ["monthly_rent_sgd"]):
            continue
        try:
            amount = Decimal(str(field.get("value")))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if (not amount.is_finite() or amount <= 0 or amount != document.monthly_rent_sgd
                or source.get("asking_rent") is None
                or Decimal(source["asking_rent"]) != document.monthly_rent_sgd):
            continue
        sources[document.listing_id] = CanonicalOwnerMonthlySource(
            listing_id=str(document.listing_id), observation_id=str(document.observation_id),
            publication_receipt_id=str(receipt.id),
            owner_identity_sha256=sha256(receipt.owner_user_id.encode()).hexdigest(), amount=amount)
    session.info["canonical_owner_monthly_sources"] = sources
    result = {}
    for key, bundle in bundles.items():
        work_checkpoint()
        result[key] = CandidateEvidence.model_validate(bundle['facts'])
    return result



def evidence_screening(*args, **kwargs):
    """Legacy data projection; canonical implementation lives with RentalDecision."""
    from api.domain.rental_decision import _source_screening
    return _source_screening(*args, **kwargs)


def advisor_rank_key(item, request, facts=None):
    price = getattr(getattr(item, "assessment", None), "qualified_monthly_price", None)
    amount = price.amount if price is not None else None
    location_miss = bool(request.soft_locations) and not any(
        r.code == "SOFT_LOCATION_MATCHED" for r in item.match_reasons
    )
    soft_misses = item.screening.soft_summary.miss_count
    alternative = location_miss or soft_misses > 0
    if request.preference_importance:
        from api.domain.advisor_ranking import WEIGHTS, preference_field
        from api.domain.preferences import PreferenceField as F

        by_field = {}
        for decision in item.screening.decisions:
            field = preference_field(decision.criterion_id)
            if field is not None:
                by_field.setdefault(field, []).append(decision.status)
        utility = sum(
            WEIGHTS[request.preference_importance.get(field, "important")]
            for field, statuses in by_field.items()
            if all(status in {D.HARD_PASS, D.SOFT_MATCH} for status in statuses)
        )
        if any(
            r.code in {"LOCATION_MATCHED", "SOFT_LOCATION_MATCHED"}
            for r in item.match_reasons
        ):
            utility += WEIGHTS[
                request.preference_importance.get(F.LOCATION_AREA, "important")
            ]
        unknown = any(
            d.status in {D.UNKNOWN, D.UNSUPPORTED} for d in item.screening.decisions
        )
        tier = 2 if unknown else 1 if alternative else 0
        return (
            tier,
            -utility,
            (amount is None, amount or 0) if request.priority == "price" else (False, 0),
            not any(r.code == "DESTINATION_COARSE_HINT" for r in item.match_reasons),
            -(
                item.document.source_updated_at.timestamp()
                if item.document.source_updated_at
                else 0
            ),
            str(item.document.listing_id),
        )
    price = (
        (amount is None, amount or 0) if request.priority == "price" else (False, 0)
    )
    # No route or comfort advantage without comparable verified evidence.
    return (
        item.eligibility.value != "eligible",
        alternative,
        price or 0,
        -item.screening.soft_summary.match_count,
        {"verified": 0, "unknown": 1, "conflict": 2}.get(facts.monthly_status, 1)
        if facts is not None
        else 0,
        not any(r.code == "DESTINATION_COARSE_HINT" for r in item.match_reasons)
        if request.destination_anchors
        else False,
        -(
            item.document.source_updated_at.timestamp()
            if item.document.source_updated_at
            else 0
        ),
        str(item.document.listing_id),
    )


def two_person_room_policy(*args, **kwargs):
    """Legacy data projection; canonical implementation lives with RentalDecision."""
    from api.domain.rental_decision import _two_person_policy
    return _two_person_policy(*args, **kwargs)


def _verified_projection_price(
    document, field: str, *, allow_missing_status: bool = False
) -> Decimal | None:
    price = getattr(document, field, None)
    statuses = document.field_statuses or {}
    raw_status = statuses.get(field)
    accepted_status = (
        isinstance(raw_status, dict) and raw_status.get("status") == FieldStatus.PRESENT
    ) or (allow_missing_status and field not in statuses)
    if (
        accepted_status
        and isinstance(price, Decimal)
        and price.is_finite()
        and price >= 0
    ):
        return price
    return None


def verified_two_occupant_monthly_price(document) -> Decimal | None:
    """A separate, explicitly normalized monthly price for two room occupants."""
    return _verified_projection_price(document, "two_occupant_rent_sgd")


def verified_advisor_monthly_price(document, request, facts, *, assessment=None) -> Decimal | None:
    """Legacy projection only: no normalized/source-offer qualification here."""
    from api.domain.rental_decision import ASSESSMENT_POLICY_VERSION
    if getattr(assessment, 'assessment_policy_version', None) != ASSESSMENT_POLICY_VERSION:
        return None
    price = assessment.qualified_monthly_price
    return price.amount if price is not None else None
