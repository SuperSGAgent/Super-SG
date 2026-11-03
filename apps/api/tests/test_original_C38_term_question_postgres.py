"""Actual rejected DIAG01 message/proposal through controlled HTTP/PG only."""
from copy import deepcopy
from uuid import uuid4

import pytest
from test_conversation_agent_postgres import postgres_engine  # noqa: F401
from test_original_C34_delivery_postgres import cold_and_replay, runtime, submit
from test_rental_task_lifecycle_v2_postgres import events_for, install_inventory_io
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

# Exact original failed diagnostic message/proposal; no private runtime dependency.
ORIGINAL = {'message': '租房广告里写“每月”是在说明付款周期吗？只解释词义，不替我找房。', 'proposal': {'reply': '不完全是。租房广告里的“每月”通常表示租金的计价单位，例如“1500新元／每月”是指一个月的租金为1500新元，并不一定代表每月付一次。实际付款周期（按月付、按季付等）要看租约约定。', 'task_context': {'goals': [{'kind': 'factual', 'actor': 'current_user', 'quote': '租房广告里写“每月”是在说明付款周期吗', 'modality': 'request'}], 'control': 'unchanged', 'version': 'rental-task-context-v2'}}}


@pytest.mark.parametrize('native', [False, True])
def test_original_term_question_delivers_without_repair_edit_search_or_resume(agent, monkeypatch, native):  # noqa: F811
    runtime(agent, monkeypatch, native)
    _, calls, measured = install_inventory_io(agent, monkeypatch)
    original = ORIGINAL
    proposal = deepcopy(original['proposal'])
    turn = {'message': original['message'], 'proposals': [{'proposal': proposal}]}
    mid = uuid4().hex
    body = submit(agent, turn, mid=mid)
    assert body['conversation_agent']['final_answer_valid'], body
    assert not body['conversation_agent']['errors']
    assert len(agent.calls) == 1 and not calls and not measured
    assert body['reply'] == proposal['reply'] + '\n\n已暂停新的找房搜索和路线查询。'
    assert not body['preference_state']['values']
    assert body['recommendation'] is None and body['search_result'] is None
    completion = next(e.payload for e in events_for(agent, body)
        if e.event_type == 'agent.task_completion')
    assert completion['status'] == 'delivered' and not completion['pending_goal_obligations'], completion
    before = {'preference_state': {'revision': 0}}
    cold, _ = cold_and_replay(agent, turn, before, body, mid, (len(agent.calls), len(calls)))
    assert cold.preferences.model_dump(mode='json') == body['preference_state']
    assert len(agent.calls) == 1 and not calls and not measured
