"""Actual leased search and persisted UI snapshot count an ad family once."""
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
from test_rental_comparison_diversity import COPY
from test_rental_progressive_contract import state

from api.domain.rental_candidate_evidence import inspect_candidate
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowToolRun, UserTask
from api.services import conversation_tools


def test_two_similar_posts_are_one_delivered_family_without_deleting_source_rows(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    rows = tuple(_listing(eligibility='needs_confirmation', rent=1300).model_copy(update={
        'title': '普通房出租广告', 'address': 'BLK 28 Kelantan Road' if index < 2 else 'Different Road',
        'description': COPY, 'advisor_evidence': inspect_candidate(title='普通房出租广告',
            description=COPY, listing_type='room', metadata={})}) for index in range(3))
    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        return inventory(*rows).model_copy(update={'projection': _projection_metadata(session)})
    monkeypatch.setattr(conversation_tools, 'search_listings', source_inventory)
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state(('budget.max_monthly_sgd', 1500, 'hard', '预算1500'),
            ('household.occupants', 1, 'hard', '一个人住')).model_dump(mode='json')
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'intent': 'preview', 'reply': '比较这三条原始候选。',
         'listing_ids': [str(row.listing_id) for row in rows], 'citations': ['source-1']}])
    response = post(agent, '按已保存的单人预算比较合适房间。')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert body['advisor']['candidate_ids'] == [str(rows[0].listing_id), str(rows[2].listing_id)]
    assert '一组线索' in body['reply'] and '未确认是否同一间实体房间' in body['reply']
    assert len(body['recommendation']['preview']) == 2
    assert len(body['search_result']['listings']) == 2  # User-facing projection only.
    assert body['conversation_agent']['tool_calls'] == 1
    with agent.factory() as session:
        receipts = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert len(receipts) == 1 and receipts[0].tool_name == 'listings.search'
        assert len(receipts[0].result['listings']) == 3  # Original search evidence retained.
        assert session.get(UserTask, agent.task).user_id == USER_ID
        ledger = session.scalar(select(RentalWorkflowEvent.payload).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.source_bound_advice'))
        assert ledger['similar_advertisement_family_members'] == [str(rows[1].listing_id)]
