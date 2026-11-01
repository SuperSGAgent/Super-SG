from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import Response, status

from api.domain.normalization import FieldStatus
from api.domain.preferences import (
    PreferenceField,
    PreferenceState,
    PreferenceStrength,
    PreferenceValue,
)
from api.domain.screening import HardOutcome
from api.domain.search import (
    CandidateEligibility,
    ListingSearchRequest,
    ListingSearchResult,
    SearchListing,
    SearchLocationResolution,
    SearchProjectionMetadata,
    SearchScreening,
)
from api.persistence.models import RentalRecommendationSnapshot, UserTask
from api.routes import recommendations as recommendation_routes
from api.security.auth import AuthenticatedPrincipal
from api.services.recommendations import RecommendationService, should_search
from api.services.rental_preferences import RentalPreferenceNotFoundError


def _state(*, revision: int = 1) -> PreferenceState:
    return PreferenceState(
        revision=revision,
        values=(
            PreferenceValue(
                field=PreferenceField.LOCATION_AREA,
                value="Toa Payoh",
                strength=PreferenceStrength.HARD,
                source_message_id="msg-1",
                evidence_text="Toa Payoh",
            ),
        ),
    )


def _listing(*, eligibility: CandidateEligibility, rent: int) -> SearchListing:
    listing_id = uuid4()
    observation_id = uuid4()
    return SearchListing(
        listing_id=listing_id,
        observation_id=observation_id,
        is_active=True,
        is_latest_observation=True,
        title=f"Home {rent}",
        description=f"普通房月租{rent}新币。合成月租广告。",
        rental_mode="shared",
        source_name="test",
        address="Toa Payoh",
        monthly_rent_sgd=Decimal(rent),
        field_statuses={"monthly_rent_sgd": FieldStatus.PRESENT},
        screening=SearchScreening(
            listing_id=listing_id,
            observation_id=observation_id,
            rule_set_version="m05-search-v1",
            decisions=(),
            overall_hard_outcome=HardOutcome.NO_HARD_CRITERIA.value,
            soft_summary={"match_count": 0, "miss_count": 0, "unknown_count": 0, "unsupported_count": 0},
        ),
        eligibility=eligibility,
        deterministic_score=Decimal(90),
        diversity_group=str(listing_id),
    )


def test_first_valid_preference_starts_progressive_search() -> None:
    assert should_search(PreferenceState()) is False
    assert should_search(_state()) is True


def test_missing_current_snapshot_is_normal_no_content(monkeypatch) -> None:
    session = MagicMock()
    transaction = MagicMock()
    transaction.__enter__.return_value = session
    monkeypatch.setattr(
        recommendation_routes.SessionFactory, "begin", lambda: transaction
    )
    service = MagicMock()
    service.current.side_effect = RentalPreferenceNotFoundError
    monkeypatch.setattr(
        recommendation_routes, "RecommendationService", lambda _: service
    )

    response = recommendation_routes.current_recommendation(
        task_id=uuid4(),
        principal=AuthenticatedPrincipal(subject="user-a", claims={}),
    )

    assert isinstance(response, Response)
    assert response.status_code == status.HTTP_204_NO_CONTENT


def test_snapshot_groups_candidates_and_binds_fact_versions() -> None:
    task_id = uuid4()
    run_id = uuid4()
    now = datetime.now(UTC)
    task = UserTask(
        id=task_id,
        user_id="user-a",
        task_type="find_home",
        status="active",
        title="Find home",
        state={},
        revision=1,
        preference_state=_state().model_dump(mode="json"),
        preference_revision=1,
        conversation_turn_sequence=1,
        created_at=now,
        updated_at=now,
        last_activity_at=now,
    )
    session = MagicMock()
    session.scalar.return_value = task
    session.scalars.return_value.all.return_value = []
    captured: list[object] = []
    session.add.side_effect = captured.append
    result = ListingSearchResult(
        rule_set_version="m05-search-v1",
        total=2,
        listings=(
            _listing(eligibility=CandidateEligibility.ELIGIBLE, rent=1800),
            _listing(eligibility=CandidateEligibility.NEEDS_CONFIRMATION, rent=2200),
        ),
        eligible_total=1,
        needs_confirmation_total=1,
        location_resolution=SearchLocationResolution(
            status="resolved", requested=("Toa Payoh",), canonical_areas=("Toa Payoh",)
        ),
        projection=SearchProjectionMetadata(
            projection_version="m05-v1",
            document_count=213,
            catalog_revision="catalog-213",
            max_projection_lag_ms=0,
            measured_at=now,
        ),
    )

    experience = RecommendationService(session).build_and_store(
        user_id="user-a",
        task_id=task_id,
        workflow_run_id=run_id,
        state=_state(),
        search_request=ListingSearchRequest(locations=("Toa Payoh",)),
        search_result=result,
    )

    assert len(experience.confirmed_matches) == 1
    assert len(experience.needs_confirmation) == 1
    assert experience.binding.catalog_revision == "catalog-213"
    assert experience.binding.observation_ids == tuple(
        item.observation_id for item in result.listings
    )
    assert len(experience.search_result.listings) == 2
    assert "待确认" in experience.high_impact_disclosures[0]
    assert experience.relaxation_proposals == ()
    assert isinstance(captured[0], RentalRecommendationSnapshot)


def test_no_results_never_applies_a_relaxation_implicitly() -> None:
    state = PreferenceState(
        revision=2,
        values=(
            PreferenceValue(
                field=PreferenceField.BUDGET_MAX_MONTHLY_SGD,
                value=1000,
                strength=PreferenceStrength.HARD,
                source_message_id="msg-2",
                evidence_text="1000",
            ),
        ),
    )
    result = ListingSearchResult(
        rule_set_version="m05-search-v1",
        total=0,
        listings=(),
        rejected_total=4,
        hard_failure_summary=(
            {
                "criterion_id": "preference:budget",
                "criterion_type": "maximum_monthly_rent_sgd",
                "count": 4,
            },
        ),
    )
    proposals = RecommendationService._relaxations(state, result)

    assert state.values[0].value == 1000
    assert proposals[0].proposed_value == "1100"
    assert "接受" in proposals[0].acceptance_message


def test_budget_relaxation_always_increases_small_values() -> None:
    state = PreferenceState(
        revision=3,
        values=(
            PreferenceValue(
                field=PreferenceField.BUDGET_MAX_MONTHLY_SGD,
                value=100,
                strength=PreferenceStrength.HARD,
                source_message_id="msg-small-budget",
                evidence_text="100",
            ),
        ),
    )
    result = ListingSearchResult(
        rule_set_version="m05-search-v1",
        total=0,
        listings=(),
        rejected_total=1,
        hard_failure_summary=(
            {
                "criterion_id": "preference:budget",
                "criterion_type": "maximum_monthly_rent_sgd",
                "count": 1,
            },
        ),
    )

    proposals = RecommendationService._relaxations(state, result)

    assert proposals[0].proposed_value == "150"
