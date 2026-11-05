"""Original intake user journey through the actual HTTP/persistence lifecycle."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    actual_responses,
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import (
    events_for,
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_composition_v2_postgres import runtime_for


@pytest.mark.parametrize('transport', ['json', 'native', 'responses'])
def test_original_intake_short_answer_is_saved_and_continues(agent, monkeypatch, transport):  # noqa: F811
    if transport == 'json':
        runtime_for(agent, monkeypatch)
    elif transport == 'native':
        qualified_runtime(agent, monkeypatch, native=True)
    else:
        actual_responses(agent, monkeypatch)
    _, calls, _ = install_inventory_io(agent, monkeypatch)
    turns = json.loads((Path(__file__).parent/'fixtures/original_user_intake_098.json').read_text())
    revision = 0
    for i, turn in enumerate(turns):
        agent.actions.append(turn['proposal'])
        mid = uuid4().hex
        response = post(agent, turn['message'], revision=revision, message_id=mid)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body['conversation_agent']['final_answer_valid'], body
        assert body['conversation_agent']['model_calls'] == 1, body
        assert 'TASK.UNACCEPTED_UNDERSTANDING' not in body['conversation_agent']['errors']
        if i == 1:
            assert body['preference_state']['consultation']['last_question_fields'] == ['household.occupants']
            assert body['advisor']['questions'][0]['question'] == body['reply']
        if i == 2:
            values = {v['field']: v['value'] for v in body['preference_state']['values']}
            assert values['household.occupants'] == 1
            assert not any(e.event_type == 'agent.task_requirement_groups' and e.payload['rejected_targets']
                for e in events_for(agent, body)), body
            assert '暂时没能处理' not in body['reply']
            before = (len(agent.calls), len(calls))
            replay = post(agent, turn['message'], revision=revision, message_id=mid)
            assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
            assert before == (len(agent.calls), len(calls))
        revision = body['preference_revision']
    values = {v['field']:v['value'] for v in body['preference_state']['values']}
    assert values['household.occupants'] == 1
    assert values['rental_mode'] == 'shared'
    assert any(v['value'] == 1390 for v in body['preference_state']['values'] if 'budget' in v['field'])


@pytest.mark.parametrize('interrupted', [False, True])
def test_unbound_or_interrupted_number_cannot_save_household(agent, monkeypatch, interrupted):  # noqa: F811
    from test_task_purpose_v2_binding import proposal
    runtime_for(agent, monkeypatch)
    install_inventory_io(agent, monkeypatch)
    revision = 0
    if interrupted:
        message = '帮我找房，预算1390左右，在 Paya Lebar 工作'
        agent.actions.append({'task_context': proposal('帮我找房', 'personal_comparison'),
            'changes': {'ideal_budget_sgd': 1390, 'workplace': 'Paya Lebar'}, 'reply': ''})
        first = post(agent, message).json()
        assert first['preference_state']['consultation']['last_question_fields'] == ['household.occupants']
        message = '先解释一下押金是什么意思'
        agent.actions.append({'task_context': proposal(message, 'factual'),
            'reply': '押金是履约保证金，具体退还条件以合同为准。'})
        body = post(agent, message, revision=first['preference_revision']).json()
        assert body['preference_state']['consultation']['last_question_fields'] == []
        revision = body['preference_revision']
    agent.actions.append({'task_context': proposal('1', 'needs'),
        'changes': {'occupants': 1, 'evidence_clauses': {'occupants': 0}}, 'reply': ''})
    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(3)])
    response = post(agent, '1', revision=revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert not any(v['field'] == 'household.occupants' for v in body['preference_state']['values'])
    assert body['conversation_agent']['tool_calls'] == 0


@pytest.mark.parametrize('native', [False, True])
def test_budget_paraphrase_cannot_erase_next_owned_question(agent, monkeypatch, native):  # noqa: F811
    from test_task_purpose_v2_binding import proposal
    qualified_runtime(agent, monkeypatch, native=native)
    install_inventory_io(agent, monkeypatch)
    agent.actions.append({'task_context': proposal('想在附近租房'),
        'changes': {'school': 'SMU'}, 'reply': ''})
    first = post(agent, '我在SMU上学，想在附近租房').json()
    agent.actions.append({'task_context': proposal('1400左右的预算', 'needs'),
        'changes': {'ideal_budget_sgd': 1400}, 'reply': '按每月约1400新币考虑。你是一个人入住吗？'})
    second = post(agent, '1400左右的预算', revision=first['preference_revision']).json()
    assert second['preference_state']['consultation']['last_question_fields'] == ['household.occupants'], second
    assert second['reply'].count('几个人') == 1 and '1400新币' not in second['reply']
    completion = next(e.payload for e in events_for(agent, second) if e.event_type == 'agent.task_completion')
    assert completion['delivery_rejection'] is None
    agent.actions.append({'task_context': proposal('1', 'needs'),
        'changes': {'occupants': 1, 'evidence_clauses': {'occupants': 0}}, 'reply': ''})
    third = post(agent, '1', revision=second['preference_revision']).json()
    assert any(v['field'] == 'household.occupants' and v['value'] == 1 for v in third['preference_state']['values']), third
