"""Real committed leased-call ledger does not retire calls denied locally."""
from dataclasses import replace
from types import SimpleNamespace

from rental_chat_test_support import USER_ID
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_progressive_recommendations import _listing
from test_rental_constraint_fidelity import preference

from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.search import ListingSearchRequest
from api.persistence.models import UserTask
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


def test_committed_local_route_budget_failures_stay_pending_not_previously_checked(agent, monkeypatch):  # noqa: F811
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
    rows = tuple(_listing(eligibility='needs_confirmation', rent=1200+i) for i in range(3))
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, SearchHomes):
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SimpleNamespace(reference_address='verified fixture reference')
            self.search_result = inventory(*rows)
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.update(row.listing_id for row in rows)
            return {'status': 'succeeded', 'listings': [self.card(row) for row in rows]}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    attempted = []
    def check(*args, **kwargs):
        attempted.append(kwargs['listing_id'])
        return {'status': 'needs_origin', 'reason': 'missing_source_reference' if len(attempted) == 1 else 'ROUTE.CALL_BUDGET_EXHAUSTED',
            'binding': {'task_id': str(agent.task), 'listing_id': str(kwargs['listing_id']),
                'catalog_revision': 'fixture-catalog'}}
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', check)
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'reply': '这些广告的通勤未完成核实。', 'intent': 'preview',
            'listing_ids': [str(row.listing_id) for row in rows]},
    ])
    response = post(agent, '请继续比较去NUS的这些房源')
    assert response.status_code == 200, response.text
    assert attempted == [row.listing_id for row in rows]
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
    assert len(context.comparison_history) == 1
    assert context.comparison_history[0].listing_ids == (rows[0].listing_id,)
    assert set(context.comparison_history[0].listing_ids).isdisjoint(row.listing_id for row in rows[1:])
