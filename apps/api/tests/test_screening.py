from copy import deepcopy
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.domain.normalization import FieldStatus
from api.domain.screening import (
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
from api.persistence.models import Listing, ListingObservation
from api.services.screening import screen_single_listing


def criterion(
    criterion_id: str,
    criterion_type: str,
    target: object,
    kind: CriterionKind = CriterionKind.HARD,
) -> ScreeningCriterion:
    return ScreeningCriterion(
        criterion_id=criterion_id, kind=kind, type=criterion_type, target=target
    )


def snapshot(**overrides: tuple[FieldStatus, object]) -> ListingSnapshot:
    values = {
        "monthly_rent_sgd": (FieldStatus.PRESENT, Decimal("4000.00")),
        "bedrooms": (FieldStatus.PRESENT, 2),
        "bathrooms": (FieldStatus.PRESENT, Decimal("2.0")),
        "floor_area_sqft": (FieldStatus.PRESENT, Decimal("800.00")),
        "furnished_status": (FieldStatus.PRESENT, "furnished"),
        "availability_date": (FieldStatus.PRESENT, date(2026, 9, 1)),
    }
    values.update(overrides)
    return ListingSnapshot(
        listing_id=uuid4(),
        observation_id=uuid4(),
        evidence={
            field: ScreeningEvidence(
                field=field,
                field_status=status,
                normalized_value=value if status == FieldStatus.PRESENT else None,
                normalization_provenance_reference=f"{field}.normalization.v1",
            )
            for field, (status, value) in values.items()
        },
    )


def evaluate(selected: ListingSnapshot, criteria: tuple[ScreeningCriterion, ...]):
    request = ScreenListingRequest(
        listing_id=selected.listing_id,
        observation_id=selected.observation_id,
        criteria=criteria,
    )
    return evaluate_listing_screening(request, selected)


def test_all_hard_rules_pass_at_exact_boundaries_and_are_explainable():
    selected = snapshot()
    result = evaluate(
        selected,
        (
            criterion("rent", CriterionType.MAX_MONTHLY_RENT_SGD, Decimal("4000.00")),
            criterion("beds", CriterionType.MIN_BEDROOMS, 2),
            criterion("baths", CriterionType.MIN_BATHROOMS, Decimal("2.0")),
            criterion("area", CriterionType.MIN_FLOOR_AREA_SQFT, Decimal(800)),
            criterion(
                "furnishing", CriterionType.ACCEPTED_FURNISHED_STATUSES, ["furnished"]
            ),
            criterion(
                "available", CriterionType.LATEST_AVAILABILITY_DATE, date(2026, 9, 1)
            ),
        ),
    )

    assert result.overall_hard_outcome == HardOutcome.HARD_PASS
    assert [item.status for item in result.decisions] == [DecisionStatus.HARD_PASS] * 6
    assert [item.criterion_id for item in result.decisions] == [
        "rent",
        "beds",
        "baths",
        "area",
        "furnishing",
        "available",
    ]
    for item in result.decisions:
        assert item.rule_id.endswith(".v1")
        assert item.rule_set_version == "spec-004-v1"
        assert item.listing_id == selected.listing_id
        assert item.observation_id == selected.observation_id
        assert item.operator in item.explanation
        assert item.evidence.normalization_provenance_reference.endswith(
            ".normalization.v1"
        )


def test_hard_failure_wins_while_unknown_remains_visible():
    selected = snapshot(bathrooms=(FieldStatus.MISSING, None))
    result = evaluate(
        selected,
        (
            criterion("rent", CriterionType.MAX_MONTHLY_RENT_SGD, Decimal("3999.99")),
            criterion("baths", CriterionType.MIN_BATHROOMS, 1),
        ),
    )
    assert [item.status for item in result.decisions] == [
        DecisionStatus.HARD_FAIL,
        DecisionStatus.UNKNOWN,
    ]
    assert result.decisions[1].reason_code == "MISSING_VALID_EVIDENCE"
    assert result.overall_hard_outcome == HardOutcome.HARD_FAIL


@pytest.mark.parametrize(
    "status", [FieldStatus.MISSING, FieldStatus.AMBIGUOUS, FieldStatus.INVALID]
)
@pytest.mark.parametrize("kind", [CriterionKind.HARD, CriterionKind.SOFT])
def test_non_present_supported_evidence_is_always_unknown(status, kind):
    selected = snapshot(floor_area_sqft=(status, None))
    result = evaluate(
        selected,
        (criterion("area", CriterionType.MIN_FLOOR_AREA_SQFT, 1, kind),),
    )
    assert result.decisions[0].status == DecisionStatus.UNKNOWN
    assert result.decisions[0].evidence.field_status == status
    assert result.decisions[0].evidence.normalized_value is None


def test_soft_match_miss_unknown_and_unsupported_are_counted_without_scoring():
    selected = snapshot(bathrooms=(FieldStatus.INVALID, None))
    result = evaluate(
        selected,
        (
            criterion("match", CriterionType.MIN_BEDROOMS, 2, CriterionKind.SOFT),
            criterion(
                "miss", CriterionType.MAX_MONTHLY_RENT_SGD, 3999, CriterionKind.SOFT
            ),
            criterion("unknown", CriterionType.MIN_BATHROOMS, 1, CriterionKind.SOFT),
            criterion("unsupported", "commute_time", 20, CriterionKind.SOFT),
        ),
    )
    assert result.overall_hard_outcome == HardOutcome.NO_HARD_CRITERIA
    assert result.soft_summary.model_dump() == {
        "match_count": 1,
        "miss_count": 1,
        "unknown_count": 1,
        "unsupported_count": 1,
    }
    assert not hasattr(result, "score")


def test_unsupported_hard_is_accounted_for_conservatively():
    selected = snapshot()
    result = evaluate(selected, (criterion("vibe", "neighborhood_vibe", "quiet"),))
    decision = result.decisions[0]
    assert decision.status == DecisionStatus.UNSUPPORTED
    assert decision.operator == "UNSUPPORTED"
    assert decision.target == "quiet"
    assert result.overall_hard_outcome == HardOutcome.UNKNOWN


def test_furnishing_membership_and_availability_deadline_do_not_infer():
    selected = snapshot()
    result = evaluate(
        selected,
        (
            criterion(
                "furnishing", CriterionType.ACCEPTED_FURNISHED_STATUSES, ["unfurnished"]
            ),
            criterion(
                "available", CriterionType.LATEST_AVAILABILITY_DATE, date(2026, 8, 31)
            ),
        ),
    )
    assert [decision.status for decision in result.decisions] == [
        DecisionStatus.HARD_FAIL,
        DecisionStatus.HARD_FAIL,
    ]


def test_duplicate_ids_and_invalid_supported_targets_reject_whole_request():
    selected = snapshot()
    duplicate = criterion("same", CriterionType.MIN_BEDROOMS, 1)
    with pytest.raises(ValidationError, match="criterion IDs must be unique"):
        ScreenListingRequest(
            listing_id=selected.listing_id,
            observation_id=selected.observation_id,
            criteria=(duplicate, duplicate),
        )
    with pytest.raises(ValidationError):
        criterion("beds", CriterionType.MIN_BEDROOMS, Decimal("1.5"))
    with pytest.raises(ValidationError):
        criterion("furnishing", CriterionType.ACCEPTED_FURNISHED_STATUSES, [])


def test_identical_input_has_identical_full_result():
    selected = snapshot()
    request = ScreenListingRequest(
        listing_id=selected.listing_id,
        observation_id=selected.observation_id,
        criteria=(criterion("rent", CriterionType.MAX_MONTHLY_RENT_SGD, 4000),),
    )
    assert evaluate_listing_screening(request, selected) == evaluate_listing_screening(
        request, selected
    )


class FakeSession:
    def __init__(self, listing, observation):
        self.listing = listing
        self.observation = observation

    def get(self, model, identity):
        if model is Listing and identity == self.listing.id:
            return self.listing
        if model is ListingObservation and identity == self.observation.id:
            return self.observation
        return None


def test_service_uses_selected_observation_provenance_and_is_read_only():
    selected = snapshot()
    fields = {
        field: {
            "status": evidence.field_status.value,
            "rule_id": evidence.normalization_provenance_reference,
        }
        for field, evidence in selected.evidence.items()
    }
    listing = SimpleNamespace(id=selected.listing_id)
    observation = SimpleNamespace(
        id=selected.observation_id,
        listing_id=selected.listing_id,
        normalization_metadata={"rule_set_version": "spec-002-v1", "fields": fields},
        asking_rent=Decimal("4000.00"),
        bedrooms=2,
        bathrooms=Decimal("2.0"),
        area_sqft=Decimal(800),
        furnishing="furnished",
        available_from=date(2026, 9, 1),
    )
    before = deepcopy(observation.__dict__)
    request = ScreenListingRequest(
        listing_id=listing.id,
        observation_id=observation.id,
        criteria=(criterion("rent", CriterionType.MAX_MONTHLY_RENT_SGD, 4000),),
    )
    result = screen_single_listing(FakeSession(listing, observation), request)
    assert result.decisions[0].evidence.normalization_provenance_reference == (
        "monthly_rent_sgd.normalization.v1"
    )
    assert observation.__dict__ == before


def test_mismatched_observation_is_rejected_without_substitution():
    selected = snapshot()
    request = ScreenListingRequest(
        listing_id=selected.listing_id,
        observation_id=selected.observation_id,
        criteria=(),
    )
    with pytest.raises(ValueError, match="snapshot identities"):
        evaluate_listing_screening(
            request,
            selected.model_copy(update={"observation_id": uuid4()}),
        )
