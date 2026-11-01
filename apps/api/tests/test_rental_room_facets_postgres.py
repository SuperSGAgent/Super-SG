"""Material source facts survive actual normal/final-timeout and paused-read SQL paths."""
import json
import re
from types import SimpleNamespace

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_rental_automatic_portfolio_postgres import install_current_portfolio
from test_rental_owned_comparison_postgres import setup_displayed

from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalWorkflowToolRun, UserTask
from api.routes import rental_chat


@pytest.mark.parametrize('forced_timeout', [False, True])
def test_actual_normal_and_true_author_timeout_deliver_same_material_condition_contrast(agent, monkeypatch, forced_timeout):  # noqa: F811
    import test_rental_automatic_portfolio_postgres as portfolio
    base = portfolio.portfolio_fixture
    def fixture():
        tools, rows = base()
        updated = tuple(row.model_copy(update={'description': row.description + (
            '房间有冷气(晚上睡觉开 8小时)步行5分钟到MRT。' if index == 0 else '房间没有冷气。')}) for index, row in enumerate(rows))
        tools.search_result = tools.search_result.model_copy(update={'listings': updated})
        return tools, updated
    monkeypatch.setattr(portfolio, 'portfolio_fixture', fixture)
    repair_only_review(monkeypatch)
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            agent.calls.append(kwargs)
            action = agent.actions.pop(0)
            if isinstance(action, Exception):
                raise action
            value = dict(action)
            if kwargs.get('schema_name') == 'rental_agent_answer_review':
                value.pop('action', None)
                value.pop('calls', None)
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(content=json.dumps(value, ensure_ascii=False), model='offline-condition-author',
                    usage=GenerationUsage(input_tokens=100, output_tokens=100, total_tokens=200)), fallback_used=False)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)
    rows, calls, revision = install_current_portfolio(agent, monkeypatch)
    agent.actions.append({'action': 'tools', 'calls': [{'tool': 'listings.search'}]})
    if forced_timeout:
        agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    else:
        agent.actions.append({'action': 'answer', 'intent': 'preview', 'reply': '比较当前广告条件与参考行程。',
            'listing_ids': [str(rows[0].listing_id), str(rows[1].listing_id)], 'citations': ['source-1']})
    message = '按当前预算和单人条件，请比较两套房源的房间条件和公共交通。'
    response = post(agent, message, message_id='material-conditions', revision=revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert body['advisor']['candidate_ids'] == [str(rows[0].listing_id), str(rows[1].listing_id)]
    assert '第1项广告明确写有空调' in body['reply'] and '第2项广告明确写没有空调' in body['reply']
    assert '8小时' in body['reply'] and '24小时' not in body['reply']
    assert '步行5分钟' not in body['reply']
    assert '22分钟' in body['reply'] and '40分钟' in body['reply']
    assert '目前没有足够可比较的房间品质依据' not in body['reply']
    assert calls == ['listings.search', 'commute.compare']
    assert ('LLM.TIMEOUT' in body['conversation_agent']['errors']) is forced_timeout
    with agent.factory() as session:
        state = session.get(UserTask, agent.task).preference_state
        assert state == body['preference_state']
        assert not any('空调' in str(value) or '冷气' in str(value) for value in state['values'])
        runs = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [run.tool_name for run in runs] == calls
    count = len(agent.calls)
    replay = post(agent, message, message_id='material-conditions', revision=revision)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == count and calls == ['listings.search', 'commute.compare']


@pytest.mark.parametrize('conflict', [False, True])
def test_actual_owned_paused_current_reads_use_same_facets_without_recommending_or_measuring(agent, monkeypatch, conflict):  # noqa: F811
    raw = [
        {'title': '普通房有空调', 'description': '普通房1人1200/月，房间'+('没有冷气。' if conflict else '有冷气(晚上睡觉开 8小时)。')+'禁止访客，禁止煮饭。'},
        {'title': '普通房850月租没有冷气', 'description': '一个人一间850/月，没有冷气，包水电。'},
    ]
    rows, first = setup_displayed(agent, monkeypatch, rows_gold=raw, rents=(1200, 850))
    agent.actions.append({'action': 'answer', 'reply': '找房已暂停。'})
    paused = post(agent, '暂停找房。', revision=first['preference_revision'])
    assert paused.status_code == 200, paused.text
    agent.actions.append({'action': 'answer', 'reply': '我会保持暂停。'})
    message = '保持暂停，只比较刚才的两套，不找新房，不重新算通勤。'
    revision = paused.json()['preference_revision']
    response = post(agent, message, message_id='paused-material', revision=revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert not body['advisor']['candidate_ids']
    # Display order is the actual source producer's order, not fixture insertion order.
    indexes = [int(re.search(r'(\d+)\. '+re.escape(row.title), body['reply']).group(1)) for row in rows]
    first_index, second_index = indexes
    assert f'第{second_index}项广告明确写没有空调' in body['reply']
    if conflict:
        assert f'第{first_index}项的空调原文互相矛盾' in body['reply']
    else:
        assert f'第{first_index}项广告明确写有空调' in body['reply'] and '8小时' in body['reply']
    with agent.factory() as session:
        saved = session.get(UserTask, agent.task).preference_state
        assert saved == body['preference_state']
        from api.services.conversation_context import load_conversation_context
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
        runs = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [run.tool_name for run in runs] == ['listings.detail', 'listings.detail']
        assert {run.parameters['listing_id'] for run in runs} == {str(row.listing_id) for row in rows}
    count = len(agent.calls)
    replay = post(agent, message, message_id='paused-material', revision=revision)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply'] and len(agent.calls) == count
