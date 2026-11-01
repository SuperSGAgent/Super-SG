"""The original-reading endpoint preserves rules without claiming a route."""
from uuid import uuid4

from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (
    agent,  # noqa: F401
    post,
    postgres_engine,  # noqa: F401
    repair_only_review,
)
from test_progressive_recommendations import _listing

from api.services import conversation_tools


def test_original_rules_survive_actual_owned_read_and_inert_replay(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    original = ('普通房900步行3分钟到地铁；冷气(晚上睡觉开8小时)；'
        'aircon night time 8hrs on timer；不能煮饭。')
    row = _listing(eligibility='needs_confirmation', rent=900).model_copy(update={
        'title': 'Source House', 'description': original})

    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        return inventory(row).model_copy(update={'projection': _projection_metadata(session)})

    monkeypatch.setattr(conversation_tools, 'search_listings', source_inventory)
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'intent': 'preview', 'reply': '只看原始广告例子，不代表符合需求。',
            'listing_ids': [str(row.listing_id)], 'citations': ['source-1']}])
    first = post(agent, '先看现有广告例子，不当作适合我的推荐。')
    assert first.status_code == 200, first.text
    agent.actions.append({'action': 'answer', 'reply': '广告原文是空调24小时，没有入住限制。'})
    message = '暂停，只核对第一套广告原文中的报价与入住限制，不找新房，不算路线。'
    mid = uuid4().hex
    response = post(agent, message, revision=first.json()['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert body['conversation_agent']['tool_calls'] == 1
    assert '普通房900步行3分钟到地铁' in body['reply']
    assert '开8小时' in body['reply'] and '8hrs on timer' in body['reply']
    assert '不能煮饭' in body['reply'] and '空调24小时' not in body['reply']
    assert '未经通勤测量' in body['reply']
    assert body['preference_state']['values'] == first.json()['preference_state']['values']
    calls = len(agent.calls)
    replay = post(agent, message, revision=first.json()['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == calls
