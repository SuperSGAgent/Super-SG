"""Rejection is a durable incomplete result, never HTTP500 or permission."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_owned_comparison_postgres import setup_displayed
from test_rental_task_lifecycle_v2_postgres import events_for, qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.config import settings
from api.domain.conversation_agent import ReadHome
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.routes import rental_chat
from api.services.conversation_tools import ConversationTools


def real_runtime(client, monkeypatch):
    qualified_runtime(client, monkeypatch)
    # Real source6 activation used 30s; release 40s is only an upper bound.
    monkeypatch.setattr(settings, 'WORKFLOW_TIME_BUDGET_MS', 30000)
    assert settings.RENTAL_AGENT_MAX_MODEL_CALLS == 4
    assert settings.RENTAL_AGENT_MAX_TOTAL_TOKENS == 40000
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            client.calls.append(kwargs)
            assert kwargs['max_output_tokens'] == 800
            assert kwargs['timeout_seconds'] <= 30
            value = client.actions.pop(0)
            if isinstance(value, LLMRuntimeError):
                raise value
            generation = GenerationResult(content=json.dumps(value, ensure_ascii=False), model='visible-scripted',
                usage=GenerationUsage(input_tokens=50, output_tokens=23, total_tokens=73))
            try:
                result = kwargs['response_model'].model_validate(value)
            except ValidationError as exc:
                from api.llm.diagnostics import validation_issues
                raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE, generation=generation,
                    validation_issues=validation_issues(exc, kwargs['response_model'])) from exc
            return SimpleNamespace(value=result, generation=generation)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)


def read_message(kind, ids):
    quote = '只核对刚才第一套广告原文' if len(ids) == 1 else '只比较刚才两套广告原文'
    message = '预算900。保持暂停，' + quote + '，不找新房不查路线。'
    purpose = proposal('预算900', 'needs')
    purpose['goals'] += proposal(message if kind == 'owned_comparison' and len(ids) > 1 else quote, kind, listing_ids=ids,
        **({'original_text': True} if kind == 'source_inspection' else {}))['goals']
    purpose.update(control='pause', control_quote='保持暂停')
    return message, purpose


def events_for_without_write(client, body):
    from sqlalchemy import select

    from api.persistence.models import RentalWorkflowEvent
    with client.factory() as session:
        return list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))


def assert_partial(client, body, expected_models):
    assert body['conversation_agent']['model_calls'] == expected_models
    assert body['conversation_agent']['total_tokens'] == 73 * expected_models
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']
    events = events_for(client, body)
    assert len([e for e in events if e.event_type == 'model.completed']) == expected_models
    from api.persistence.models import RentalWorkflowRun
    with client.factory() as session:
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        assert run.time_budget_ms == 30000 and run.max_tool_calls == 4
    proof = next(e.payload for e in events if e.event_type == 'agent.task_completion')
    assert proof['status'] != 'delivered'
    return events


def test_source_scope_business_valueerror_has_safe_http_rejection_and_usage(agent, monkeypatch):  # noqa: F811
    from api.domain.conversation_agent import UpdatePreferences

    rows, first = setup_displayed(agent, monkeypatch)
    real_runtime(agent, monkeypatch)
    # A single source remains invalid for two-source comparison. Independently
    # validated current budget is saved once; the bad source is NOT authority.
    message, purpose = read_message('owned_comparison', [str(rows[0].listing_id)])
    calls = []
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        assert isinstance(call, UpdatePreferences), 'Pending source goal cannot read/search/route'
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    agent.actions.extend([{'task_context': purpose, 'changes': {'budget_ceiling_sgd': 900}, 'reply': ''},
        LLMRuntimeError(LLMErrorCode.TIMEOUT, generation=GenerationResult(content='{}', model='visible-scripted',
            usage=GenerationUsage(total_tokens=73)))])
    mid = uuid4().hex
    response = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == ['preferences.propose'] and body['conversation_agent']['tool_calls'] == 1
    assert 'TASK.SOURCE_SCOPE_NOT_BOUND' in body['conversation_agent']['errors']
    events = assert_partial(agent, body, 1)
    visible = [e.payload for e in events if e.event_type == 'agent.task_visible_proposal']
    assert len(visible) == 1 and visible[0]['status'] == 'accepted'
    assert visible[0]['visible_arguments']['changes'] == {'budget_ceiling_sgd': 900}
    checkpoints = [e.payload['state'] for e in events if e.event_type == 'agent.rental_task_checkpoint']
    final = checkpoints[-1]
    target = {'field': 'budget.max_monthly_sgd', 'action': 'set'}
    assert target in final['update_obligation']['accepted']
    assert target not in final['update_obligation']['unresolved']
    assert final['search_paused'] and not any(goal['listing_ids'] for goal in final['purpose']['goals'])
    pending = final['unresolved_goal_obligations']
    assert len(pending) == 1 and pending[0]['goal']['kind'] == 'owned_comparison'
    assert pending[0]['goal']['listing_ids'] == [str(rows[0].listing_id)]
    assert pending[0]['missing'] == ['TASK.SOURCE_SCOPE_NOT_BOUND']
    assert all(goal['kind'] != 'owned_comparison' for goal in final['purpose']['goals'])
    assert next(v['value'] for v in body['preference_state']['values'] if v['field'] == 'budget.max_monthly_sgd') == 900
    assert body['preference_revision'] == first['preference_revision'] + 1
    assert body['advisor']['candidate_ids'] == []
    assert body['recommendation'] is None or not any(body['recommendation'][key]
        for key in ('confirmed_matches', 'alternatives', 'preview', 'needs_confirmation'))
    before = len(agent.calls), list(calls)
    replay = post(agent, message, revision=first['preference_revision'], message_id=mid).json()
    assert replay['replayed'] and replay['preference_state'] == body['preference_state']
    assert (len(agent.calls), calls) == before


@pytest.mark.parametrize('kind,bad_field_shape', [('owned_comparison', False), ('source_inspection', False), ('source_inspection', True)])
def test_rejected_update_then_valid_understanding_never_borrows_stale_needs_but_independent_read_allowed(agent, monkeypatch, kind, bad_field_shape):  # noqa: F811
    rows, first = setup_displayed(agent, monkeypatch)
    real_runtime(agent, monkeypatch)
    ids = [str(r.listing_id) for r in rows] if kind == 'owned_comparison' else [str(rows[0].listing_id)]
    message, purpose = read_message(kind, ids)
    reads = []; original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, ReadHome):
            reads.append(str(call.listing_id))
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    # Real runtime malformed envelope retains visible target/73 usage; no bare
    # Pydantic error or fabricated authority enters the orchestration fixture.
    bad_changes = {'operations': [{'f': ['budget.max_monthly_sgd'], 'v': 900, 's': 'hard', 'q': '预算900'}]} if bad_field_shape else {'budget_ceiling_sgd': 'not-a-number'}
    agent.actions.extend([{'task_context': purpose, 'changes': bad_changes, 'reply': ''},
        {'task_context': purpose, 'reply': '只核对已授权来源，不采纳未成功的预算修改。'},
        LLMRuntimeError(LLMErrorCode.TIMEOUT, generation=GenerationResult(content='{}', model='visible-scripted', usage=GenerationUsage(total_tokens=73)))])
    mid = uuid4().hex
    response = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert reads == ([] if kind == 'owned_comparison' else ids), body
    assert_partial(agent, body, body['conversation_agent']['model_calls'])
    assert body['conversation_agent']['model_calls'] <= 4
    assert next(v['value'] for v in body['preference_state']['values'] if v['field'] == 'budget.max_monthly_sgd') == 1477
    events = events_for_without_write(agent, body)
    final = [event.payload['state'] for event in events if event.event_type == 'agent.rental_task_checkpoint'][-1]
    assert final['search_paused']
    expected_target = {'field': 'unknown', 'action': 'unknown'} if bad_field_shape else {'field': 'budget.max_monthly_sgd', 'action': 'set'}
    assert expected_target in final['update_obligation']['unresolved']
    if kind == 'owned_comparison':
        assert not body['advisor']['candidate_ids']
    else:
        assert body['advisor']['action'] == 'preview'
        assert body['advisor']['candidate_ids'] == ids
        assert body['recommendation']['confirmed_matches'] == []
        assert body['recommendation']['alternatives'] == []
        assert all(not card['satisfied'] and card['why_suitable'] is None for card in body['recommendation']['preview'])
    before = len(agent.calls), len(reads)
    assert post(agent, message, revision=first['preference_revision'], message_id=mid).json()['replayed']
    assert (len(agent.calls), len(reads)) == before
