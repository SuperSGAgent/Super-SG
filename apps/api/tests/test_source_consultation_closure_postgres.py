"""Real leased dispatch/receipts, mocked author/inventory; isolated DB only."""
from dataclasses import replace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (
    agent,  # noqa: F401
    post,
    postgres_engine,  # noqa: F401
    repair_only_review,
)
from test_progressive_recommendations import _listing

from api.domain.conversation_agent import ReadHome
from api.persistence.models import (
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)
from api.routes import rental_chat
from api.services import conversation_tools
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('mode', ['success', 'first_failure', 'all_failure', 'one_slot', 'first_only', 'first_only_proposed', 'already_read'])
def test_answer_without_reads_closes_owned_sources_in_same_budget_and_pause(agent, monkeypatch, mode):  # noqa: F811
    repair_only_review(monkeypatch)
    if mode == 'one_slot':
        resolver = rental_chat.resolve_agent_release_plan
        def limited(*args, **kwargs):
            plan = resolver(*args, **kwargs)
            return replace(plan, served=replace(plan.served,
                policy={**plan.served.policy, 'max_tool_calls_per_turn': 1}))
        monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', limited)
    rows = tuple(_listing(eligibility='needs_confirmation', rent=1100+i).model_copy(update={
        'title': name, 'description': text}) for i, (name, text) in enumerate([
            ('Alpha House', '小房600/月，普通房单人900。'),
            ('Beta House', '夫妻双人1200/月，水电网另摊。'),
            ('Gamma House', '单人1300/月包水电网。')]))
    limited_queries = []
    def source_inventory(session, request, **kwargs):
        subset = kwargs.get('only_listing_ids')
        if subset is not None:
            assert set(subset) == {row.listing_id for row in rows}
            limited_queries.append(tuple(subset))
        from api.services.search import _projection_metadata
        return inventory(*rows).model_copy(update={'projection': _projection_metadata(session)})
    monkeypatch.setattr(conversation_tools, 'search_listings', source_inventory)
    original_execute = ConversationTools.execute
    executed = []
    def execute(self, call, **kwargs):
        executed.append(call)
        if isinstance(call, ReadHome):
            assert call.listing_id in self.historical_listing_ids
            if mode == 'all_failure' or (mode == 'first_failure' and call.listing_id == rows[0].listing_id):
                raise ValueError('LISTING_OUTSIDE_CURRENT_SEARCH')
        return original_execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'reply': '以下仅为广告示例，不代表适合你。', 'intent': 'preview',
         'listing_ids': [str(row.listing_id) for row in rows], 'citations': ['source-1']}])
    first_response = post(agent, '先浏览现有广告例子，不当成适合我的推荐。')
    assert first_response.status_code == 200, first_response.text
    first = first_response.json()
    assert first['conversation_agent']['final_answer_valid']
    executed.clear(); limited_queries.clear()
    with agent.factory() as session:
        displayed = load_conversation_context(session, user_id=USER_ID, task_id=agent.task).historical_candidate_refs
    first_owned_id = displayed[0]['listing_id']
    model_before = len(agent.calls)
    if mode in {'first_only_proposed', 'already_read'}:
        proposed = (next(row.listing_id for row in rows if str(row.listing_id) != first_owned_id)
                    if mode == 'first_only_proposed' else rows[0].listing_id)
        agent.actions.append({'action': 'tools', 'calls': [{'tool': 'listings.detail',
            'listing_id': str(proposed)}]})
    agent.actions.append({'action': 'answer', 'reply': '目前无法读取已展示广告原文。'})
    message = ('暂停，只核对已展示广告中的第一套广告原文。' if mode.startswith('first_only') else
        '暂停，核对已展示广告：哪些是明确双人总月租，哪些水电另计？')
    mid = uuid4().hex
    response = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    expected = 1 if mode == 'one_slot' or mode.startswith('first_only') else 3
    assert len(executed) == expected and all(isinstance(call, ReadHome) for call in executed)
    assert len({call.listing_id for call in executed}) == expected
    if mode.startswith('first_only'):
        assert str(executed[0].listing_id) == first_owned_id
    assert body['conversation_agent']['tool_calls'] == expected
    assert body['conversation_agent']['model_calls'] <= 4
    assert body['preference_state']['values'] == first['preference_state']['values']
    assert body['conversation_agent']['final_answer_valid']
    assert '找房仍暂停' in body['reply']
    if mode == 'all_failure':
        assert 'LISTING_OUTSIDE_CURRENT_SEARCH' in body['reply'] and '读取失败' in body['reply']
        assert not body['advisor']['candidate_ids']
    else:
        assert '原文节选' in body['reply'] and '900/月' not in body['reply']
        assert len(body['advisor']['candidate_ids']) == expected - (mode == 'first_failure')
        if mode == 'one_slot': assert '另有2条' in body['reply']
    with agent.factory() as session:
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        receipts = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id)))
        assert len(receipts) == expected and all(receipt.tool_name == 'listings.detail' for receipt in receipts)
        assert run.max_tool_calls == (1 if mode == 'one_slot' else 4)
        assert all(receipt.status in {'succeeded','failed'} for receipt in receipts)
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
        assert list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.source_consultation_closure')))
    count = len(agent.calls)
    assert post(agent, message, revision=first['preference_revision'], message_id=mid).json()['replayed']
    assert len(agent.calls) == count and len(executed) == expected
    assert count - model_before <= 4
