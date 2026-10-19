from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from test_advisor_ranking import candidate, inventory, preferences

from api.domain.advisor_ranking import (
    RANKING_VERSION,
    SCORE_VERSION,
    rank_search_result,
)
from api.domain.rental_advisor import AdvisorDecision
from api.domain.search import ListingSearchRequest
from api.services.recommendations import RecommendationService
from api.services.rental_preferences import RentalPreferenceRevisionConflictError


def test_snapshot_binds_owner_revision_policy_facts_and_expiry_without_mutation():
    state = preferences()
    result = rank_search_result(state, inventory(candidate()))
    before = result.model_dump_json()
    task_id, run_id = uuid4(), uuid4()
    session = MagicMock()
    session.scalar.return_value = SimpleNamespace(preference_revision=1)
    session.scalars.return_value.all.return_value = []
    advisor = AdvisorDecision(
        action="no_suitable_candidates",
        candidate_ids=(str(result.listings[0].listing_id),),
        preference_revision=1,
        summary="明确软取舍，不放宽硬条件",
    )
    snapshot = RecommendationService(session).build_and_store(
        user_id="owner",
        task_id=task_id,
        workflow_run_id=run_id,
        state=state,
        search_request=ListingSearchRequest(advisor_policy=True),
        search_result=result,
        advisor=advisor,
    )
    assert snapshot.binding.owner_scope == "owner"
    assert snapshot.binding.preference_revision == 1
    assert snapshot.binding.ranking_policy_version == RANKING_VERSION
    assert snapshot.binding.score_version == SCORE_VERSION
    assert snapshot.binding.listing_fact_revisions == {
        str(result.listings[0].listing_id): str(result.listings[0].observation_id)
    }
    assert snapshot.binding.expires_at > datetime.now(UTC)
    assert snapshot.alternatives[0].why_suitable
    assert snapshot.alternatives[0].next_verification
    assert result.model_dump_json() == before


def test_stale_preference_cannot_write_a_new_snapshot():
    session = MagicMock()
    session.scalar.return_value = SimpleNamespace(preference_revision=2)
    with pytest.raises(RentalPreferenceRevisionConflictError):
        RecommendationService(session).build_and_store(
            user_id="owner",
            task_id=uuid4(),
            workflow_run_id=uuid4(),
            state=preferences(),
            search_request=ListingSearchRequest(),
            search_result=inventory(),
            advisor=AdvisorDecision(
                action="ask", preference_revision=1, summary="fixture"
            ),
        )
    session.add.assert_not_called()


def test_unknown_cards_are_private_provisional_group_never_confirmed_match():
    state = preferences()
    result = rank_search_result(state, inventory(candidate("UNKNOWN", "UNKNOWN")))
    session = MagicMock()
    session.scalar.return_value = SimpleNamespace(preference_revision=1)
    session.scalars.return_value.all.return_value = []
    advisor = AdvisorDecision(
        action="no_suitable_candidates",
        candidate_ids=(str(result.listings[0].listing_id),),
        preference_revision=1,
        summary="待核实，不是正式匹配",
    )
    snapshot = RecommendationService(session).build_and_store(
        user_id="owner",
        task_id=uuid4(),
        workflow_run_id=uuid4(),
        state=state,
        search_request=ListingSearchRequest(advisor_policy=True),
        search_result=result,
        advisor=advisor,
    )
    assert not snapshot.confirmed_matches and not snapshot.alternatives
    assert len(snapshot.needs_confirmation) == 1
    assert snapshot.needs_confirmation[0].listing.advisor_group == "pending"
    assert snapshot.needs_confirmation[0].satisfied == ()
    assert "仅供初步核对" in snapshot.needs_confirmation[0].why_suitable
