"""Real migrated PG snapshot invalidation, not metadata-only SQL fixtures."""
import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_rental_source_party_binding_v9b_postgres import postgres_engine  # noqa: F401
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.preferences import PreferenceState
from api.persistence.models import UserTask


@pytest.mark.parametrize('prior_revision', [None, 'owned-conversation-provenance-20261101-r4',
    'owned-conversation-provenance-20261102-r8', 'owned-conversation-provenance-20261103-r9',
    'owned-conversation-provenance-20261103-r10', 'owned-conversation-provenance-20261103-r12',
    'owned-conversation-provenance-20261103-r13', 'owned-conversation-provenance-20261103-r14', 'owned-conversation-provenance-20261103-r15'])
def test_prior_v4_snapshot_is_readable_but_stale_after_new_semantic_epoch(agent, monkeypatch, prior_revision):  # noqa: F811
    from copy import deepcopy

    from test_candidate_authority_spec095_postgres import (
        test_actual_source_cache_search_card_persist_current_authority_agree,
    )

    from api.domain.preference_identity import state_identity
    from api.domain.rental_decision import ASSESSMENT_POLICY_VERSION, _identity
    from api.persistence.models import RentalRecommendationSnapshot
    from api.services.recommendations import RecommendationService

    captured = []
    original = RecommendationService.build_and_store
    def capture(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        captured.append(result.json_payload())
        return result
    with monkeypatch.context() as recording:
        recording.setattr(RecommendationService, 'build_and_store', capture)
        test_actual_source_cache_search_card_persist_current_authority_agree(
            agent, '一个人住900一个月。', 900, 1, True)
    assert len(captured) == 1
    current = captured[0]
    with agent.factory.begin() as session:
        snapshot = session.scalar(select(RentalRecommendationSnapshot).where(
            RentalRecommendationSnapshot.task_id == agent.task))
        task = session.get(UserTask, agent.task)
        state = PreferenceState.model_validate(task.preference_state)
        prior = deepcopy(current)
        prior['binding']['assessment_context_identity'] = _identity([
            ASSESSMENT_POLICY_VERSION, *([prior_revision] if prior_revision else ()), str(USER_ID), str(agent.task), state.revision,
            state_identity(state), prior['binding']['catalog_revision']])
        snapshot.response_payload = prior
        snapshot_id = snapshot.id
    with agent.factory() as session:
        loaded = RecommendationService(session).current(user_id=USER_ID, task_id=agent.task)
        assert loaded.binding.context_current is False
        assert session.get(RentalRecommendationSnapshot, snapshot_id).response_payload == prior
    with agent.factory.begin() as session:
        session.get(RentalRecommendationSnapshot, snapshot_id).response_payload = current
    with agent.factory() as session:
        assert RecommendationService(session).current(user_id=USER_ID, task_id=agent.task).binding.context_current
