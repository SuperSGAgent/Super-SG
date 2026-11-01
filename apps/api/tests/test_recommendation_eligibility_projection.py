"""Public cards cannot bypass the rental eligibility contract via action labels."""
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_advisor import AdvisorDecision
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import decision_evidence
from api.domain.search import (
    CandidateEligibility,
    ListingSearchRequest,
    ListingSearchResult,
    SearchListing,
    SearchScreening,
)
from api.services.recommendations import (
    CandidateAssessmentConflictError,
    RecommendationService,
)


def listing(*, description="Room available", group="primary"):
    lid, oid = uuid4(), uuid4()
    return SearchListing(
        listing_id=lid, observation_id=oid, is_active=True,
        is_latest_observation=True, title="Advertised room", description=description,
        source_name="source", monthly_rent_sgd=Decimal(1300),
        eligibility=CandidateEligibility.ELIGIBLE, deterministic_score=Decimal(90),
        field_statuses={}, diversity_group=str(lid), advisor_group=group,
        screening=SearchScreening(
            listing_id=lid, observation_id=oid, rule_set_version="rules",
            decisions=(), overall_hard_outcome="HARD_PASS", soft_summary={},
        ),
    )


def accepted_context():
    # These are accepted user facts, separate from the advertisement fixture.
    return PreferenceState(values=(
        PreferenceValue(field="household.occupants", value=1, strength="hard",
                        source_message_id="user", evidence_text="一人入住"),
        PreferenceValue(field="budget.max_monthly_sgd", value=1500, strength="hard",
                        source_message_id="user", evidence_text="总预算1500"),
    ))


def decision(row, outcome="pass"):
    # Build the original test's source scenario, then obtain the sole producer's
    # result. A fabricated versionless Female-only judgement is not authority.
    if outcome in {"conflict", "needs_user"} and "Female only" not in row.description:
        row.description += " Female only."
    if outcome != "needs_source":
        row.description += " Single occupancy 1300 per month."
    row.advisor_evidence = inspect_candidate(
        title=row.title or "", description=row.description, listing_type="room",
        metadata={}, lease_term=None,
    )
    return decision_evidence(row, accepted_context(),
        reports=("实际入住者是男生",) if outcome == "conflict" else ())


def build(rows, *, action="recommend", decisions=None, inspection=(), pending=False,
          selected=None, advisor=True, state=None):
    state = state if state is not None else accepted_context()
    session = MagicMock()
    session.scalar.return_value = type("Task", (), {
        "preference_state": state.model_dump(mode="json"), "preference_revision": 0,
    })()
    advice = AdvisorDecision(
        action=action, candidate_ids=tuple(str(r.listing_id) for r in (rows if selected is None else selected)),
        preference_revision=0, summary="Original advice",
    ) if advisor else None
    experience = RecommendationService(session).build_and_store(
        user_id="owner", task_id=uuid4(), workflow_run_id=uuid4(), state=state,
        search_request=ListingSearchRequest(), search_result=ListingSearchResult(
            rule_set_version="rules", total=len(rows), listings=tuple(rows),
        ), advisor=advice, decision_by_listing_id=decisions,
        source_inspection_ids=inspection, allow_source_pending=pending,
    )
    return experience, session


@pytest.mark.parametrize("action", ["recommend", "preview", "advise", "ask", "confirm"])
@pytest.mark.parametrize("outcome", ["conflict", "needs_user", "needs_source"])
@pytest.mark.parametrize("group", ["primary", "alternative", "pending"])
def test_personal_output_never_launders_conflict_or_unknown_user(action, outcome, group):
    row = listing(group=group)
    got, session = build([row], action=action,
                         decisions={str(row.listing_id): decision(row, outcome)})
    assert got.candidate_count == 0
    assert got.search_result.listings == ()
    assert got.advisor.candidate_ids == ()
    assert got.binding.observation_ids == ()
    assert got.binding.listing_fact_revisions == {}
    assert got.selection_advice.status == "withheld"
    assert got.selection_advice.compared_candidate_ids == ()
    snapshot = session.add.call_args.args[0].response_payload
    assert snapshot["search_result"]["listings"] == []
    assert snapshot["advisor"]["candidate_ids"] == []


@pytest.mark.parametrize("action", ["recommend", "preview", "advise", "ask"])
@pytest.mark.parametrize("outcome", ["conflict", "needs_user", "needs_source", "pass"])
def test_actual_source_inspection_is_raw_only_never_a_match(action, outcome):
    row = listing()
    got, _ = build([row], action=action, decisions={row.listing_id: decision(row, outcome)},
                   inspection=[row.listing_id])
    assert got.confirmed_matches == ()
    assert got.alternatives == ()
    assert len(got.preview) == 1
    card = got.preview[0]
    assert card.category == "needs_confirmation"
    assert card.satisfied == ()
    assert card.why_suitable is None
    assert card.listing.eligibility == CandidateEligibility.NEEDS_CONFIRMATION
    assert card.listing.advisor_group == "pending"
    assert card.listing.screening.overall_hard_outcome == "UNKNOWN"
    assert card.listing.description == row.description
    assert got.selection_advice.status == "withheld"
    assert got.selection_advice.compared_candidate_ids == ()


def test_source_scope_does_not_authorize_sibling_or_hidden_rows():
    allowed, blocked = listing(), listing()
    got, _ = build([allowed, blocked], action="preview",
                   decisions={r.listing_id: decision(r, "needs_user") for r in [allowed, blocked]},
                   inspection=[allowed.listing_id, uuid4()])
    assert [c.listing.listing_id for c in got.preview] == [allowed.listing_id]
    assert [r.listing_id for r in got.search_result.listings] == [allowed.listing_id]
    assert got.advisor.candidate_ids == (str(allowed.listing_id),)


def test_source_pending_needs_explicit_permission_and_cannot_make_user_unknown_pending():
    source, user = listing(), listing()
    got, _ = build([source, user], decisions={
        source.listing_id: decision(source, "needs_source"),
        user.listing_id: decision(user, "needs_user"),
    }, pending=True)
    assert got.confirmed_matches == ()
    assert len(got.needs_confirmation) == 1
    card = got.needs_confirmation[0]
    assert card.listing.listing_id == source.listing_id
    assert card.why_suitable is None
    assert card.category == "needs_confirmation"
    assert got.selection_advice.status == "withheld"


def test_legacy_no_mapping_still_finds_material_raw_ad_condition():
    row = listing(description="Female only. No cooking allowed. Living with owner.")
    got, _ = build([row])
    assert got.candidate_count == 0
    assert got.search_result.listings == ()


def test_wrong_observation_decision_cannot_authorize_restricted_ad():
    row = listing(description="Female only. No cooking allowed.")
    wrong = decision(row).model_copy(update={"observation_id": str(uuid4())})
    with pytest.raises(CandidateAssessmentConflictError):
        build([row], decisions={row.listing_id: wrong})


def test_projection_does_not_require_live_availability_for_compatible_advertised_conditions():
    row = listing()
    got, _ = build([row], decisions={row.listing_id: decision(row)})
    assert [c.listing.listing_id for c in got.confirmed_matches] == [row.listing_id]
    assert got.confirmed_matches[0].route_evidence_id is None


def test_legacy_no_advisor_also_filters_unknown_user_conditions():
    row = listing(description="Female only. No cooking allowed.")
    got, _ = build([row], advisor=False)
    assert got.confirmed_matches == ()
    assert got.search_result.listings == ()


def test_foreign_listing_decision_cannot_authorize_restricted_ad():
    row = listing(description="Female only. No cooking allowed.")
    wrong = decision(row).model_copy(update={"listing_id": str(uuid4())})
    with pytest.raises(CandidateAssessmentConflictError):
        build([row], decisions={row.listing_id: wrong})


def test_action_label_cannot_bypass_unexplained_domain_clarification():
    row = listing()
    unknown = decision(row).model_copy(update={
        "eligibility": "needs_clarification", "conditions": (),
    })
    got, _ = build([row], action="preview", decisions={row.listing_id: unknown}, pending=True)
    assert got.candidate_count == 0
