"""Known typed route failure finishes without an author inventing a price."""
from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_progressive_recommendations import _listing
from test_rental_constraint_fidelity import preference

from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.search import ListingSearchRequest
from api.persistence.models import RentalWorkflowEvent, UserTask
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('force_author_rejection', [False, True])
def test_posttool_owned_budget_failure_finishes_without_next_price_author(agent, monkeypatch, force_author_rejection):  # noqa: F811
    original_resolver = rental_chat.resolve_agent_release_plan
    def resolver(*args, **kwargs):
        selected = original_resolver(*args, **kwargs)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            'conversation_route_tool_enabled': True, 'conversation_review_mode': 'on_rejection'}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolver)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = PreferenceState(values=(
            preference('destination.school', 'NUS'), preference('budget.max_monthly_sgd', 1500),
            preference('household.occupants', 1))).model_dump(mode='json')
    text = '普通房单人1300/月，男女不限，无屋主同住。家具齐全。'
    row = _listing(eligibility='needs_confirmation', rent=1300).model_copy(update={
        'title': 'Alpha House', 'description': text,
        'advisor_evidence': inspect_candidate(title='Alpha House', description=text, listing_type='room', metadata={})})
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, SearchHomes):
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SimpleNamespace(reference_address='verified fixture reference')
            from api.services.search import _projection_metadata
            self.search_result = inventory(row).model_copy(update={'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.add(row.listing_id)
            result = {'status': 'succeeded', 'listings': [self.card(row)],
                'catalog_revision': self.search_result.projection.catalog_revision}
            return result
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    attempted = []
    def check(*args, **kwargs):
        attempted.append(kwargs['listing_id'])
        return {'status': 'unavailable', 'reason': 'ROUTE.CALL_BUDGET_EXHAUSTED',
            'binding': {'task_id': str(agent.task), 'listing_id': str(row.listing_id),
                'observation_id': str(row.observation_id), 'catalog_revision': kwargs['catalog_fence']}}
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', check)
    if force_author_rejection:
        from api.services import conversation_agent, rental_completion
        actual_controlled = rental_completion.controlled_route_failure
        seen = []
        def postpone_once(tools):
            seen.append(True)
            return None if len(seen) == 1 else actual_controlled(tools)
        monkeypatch.setattr(rental_completion, 'controlled_route_failure', postpone_once)
        actual_bind = conversation_agent.bind_execution_evidence
        def reject_personal_draft(answer, tools, **kwargs):
            if '1200' in answer.reply:
                raise ValueError('RENTAL.PERSONAL_DELIVERY_NOT_SOURCE_BOUND')
            return actual_bind(answer, tools, **kwargs)
        monkeypatch.setattr(conversation_agent, 'bind_execution_evidence', reject_personal_draft)
    bad_draft = {'action': 'answer', 'reply': 'Alpha House每月1200，适合你。',
        'intent': 'preview', 'listing_ids': [], 'citations': ['source-1']}
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.search'}, {'tool': 'commute.compare'}]},
        bad_draft,
    ])
    response = post(agent, '请按已有的单人预算比较去NUS的房源')
    assert response.status_code == 200, response.text
    body = response.json()
    assert attempted == [row.listing_id]
    if force_author_rejection:
        assert 2 <= body['conversation_agent']['model_calls'] <= 4
        assert not agent.actions
        assert 'RENTAL.PERSONAL_DELIVERY_NOT_SOURCE_BOUND' in body['conversation_agent']['errors']
    else:
        assert body['conversation_agent']['model_calls'] == 1
        assert agent.actions == [bad_draft]  # Known outcome is not sent to another author.
    assert body['conversation_agent']['final_answer_valid']
    assert '调用或并发限制' in body['reply'] and '不代表没有房源' in body['reply']
    assert '1200' not in body['reply']
    assert not body['recommendation']['advisor']['candidate_ids']
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.route_failure_completed'))
        assert event is not None and event.payload['matching_completed'] is False
        assert event.payload['reason'] == 'local_limit'
        assert event.payload['no_new_model_or_provider_calls'] is True
        assert bool(event.payload.get('after_author_rejection')) is force_author_rejection
