"""Rejected optional compact parent cannot abort independent current needs."""
import json
import os
import subprocess
import sys
import traceback
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_owned_pending_goal_continuation_postgres import first_browse
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.rental_progressive import TaskProposalBindingError
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import (
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
    UserTask,
)
from api.services import rental_task_correction as correction

MESSAGE = '我一个人住，房租最多1550，而且必须能做饭。'


def original_proposal():
    context = proposal('我一个人住', 'needs')
    context['goals'] += proposal('先给两条广告让我有个数吧', 'source_browse', display_count=2)['goals']
    return {'task_context': context, 'changes': {
        'budget_ceiling_sgd': 1550, 'occupants': 2, 'cooking_required': True}, 'reply': ''}


def assert_subset(body):
    values = {item['field']: item['value'] for item in body['preference_state']['values']}
    assert values['cooking.required'] is True
    assert 'budget.max_monthly_sgd' not in values and 'household.occupants' not in values
    assert not body.get('recommendation') and not body['advisor']['candidate_ids']
    assert 'TASK_COMPLETE' not in body['advisor']['reason_codes']


def assert_owned_subset(client, body):
    with client.factory() as session:
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == run.id)))
        assert len(rows) == run.tool_calls_used == 1 and rows[0].status == 'succeeded'
        assert rows[0].tool_name == 'preferences.propose'
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id,
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        state = event.payload['state']
        assert [g['kind'] for g in state['purpose']['goals']] == ['needs']
        assert state['update_obligation']['unresolved']
        assert all(n['tool'] != 'listings.search' for n in state['nodes'])
        proof = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.task_completion'))
        assert proof.payload['status'] == 'partial'
        assert proof.payload['retained_work'] and all(
            not entry['execution_authorized'] for entry in proof.payload['retained_work'])
        proposal_event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id,
            RentalWorkflowEvent.event_type == 'agent.task_visible_proposal')
            .order_by(RentalWorkflowEvent.sequence).limit(1))
        assert proposal_event.payload['status'] == 'partially_accepted'
        assert proposal_event.payload['issues'] == [{
            'path': 'task_context.goals.1.quote', 'reason': 'TASK.PURPOSE_QUOTE_NOT_FOUND'}]
        stored = session.get(UserTask, client.task).preference_state
        assert stored == body['preference_state']
        return json.loads(json.dumps(event.payload))


def actual_responses_runtime(monkeypatch):
    """Keep the original packet/limits; exercise the serving encoder, not a size stub."""
    import test_owned_pending_goal_continuation_postgres as continuation

    from api.config import settings
    from api.llm import chatgpt_plan
    from api.llm.runtime import AgentRuntime
    from api.routes import rental_chat

    original_runtime = continuation.qualified_runtime
    submitted = []

    def qualified(client, patch, **kwargs):
        original_runtime(client, patch, **kwargs)
        original_release = rental_chat.resolve_agent_release_plan

        def release(*args, **kwargs):
            selected = original_release(*args, **kwargs)
            endpoint = replace(selected.served.primary, base_url=chatgpt_plan.ORIGIN,
                model='gpt-6.1-sol', membership_authorized=True, provider_type='openai',
                api_key=None, api_key_env=None, capabilities={**selected.served.primary.capabilities,
                    'chatgpt_plan': True, 'json_schema': False, 'json_object': True})
            return replace(selected, served=replace(selected.served, primary=endpoint))

        patch.setattr(rental_chat, 'resolve_agent_release_plan', release)

        def handler(request):
            submitted.append(request.content)
            value = client.actions.pop(0)
            if isinstance(value, Exception):
                assert isinstance(value, LLMRuntimeError) and value.code == LLMErrorCode.TIMEOUT
                raise httpx.ReadTimeout('Original controlled repair timeout', request=request)
            response = {'status': 'completed', 'model': 'gpt-6.1-sol', 'output': [
                {'type': 'message', 'content': [{'type': 'output_text',
                    'text': json.dumps(value, ensure_ascii=False)}]}],
                'usage': {'input_tokens': 50, 'output_tokens': 23, 'total_tokens': 73}}
            return httpx.Response(200, text='data: ' + json.dumps(
                {'type': 'response.completed', 'response': response}) + '\n\n')

        def no_compatible_transport(*args, **kwargs):
            raise AssertionError('Unexpected compatible network transport')

        http_client = httpx.Client
        patch.setattr(httpx, 'post', no_compatible_transport)
        patch.setattr(chatgpt_plan.httpx, 'Client', lambda **kwargs: http_client(
            **kwargs, transport=httpx.MockTransport(handler)))
        patch.setattr(chatgpt_plan, '_access_token', lambda timeout: 'fixture-no-network')
        patch.setattr(settings, 'CHATGPT_PLAN_LOCAL_ENABLED', True)
        patch.setattr(settings, 'CHATGPT_PLAN_CREDENTIALS_FILE', 'fixture-not-read')
        patch.setattr(settings, 'APP_ENV', 'test')

        class Runtime:
            def __init__(self, selected):
                assert selected.primary.capabilities['chatgpt_plan']
                self.actual = AgentRuntime(selected)

            def generate_structured(self, **kwargs):
                client.calls.append(kwargs)
                return self.actual.generate_structured(**kwargs)

        patch.setattr(rental_chat, 'AgentRuntime', Runtime)

    monkeypatch.setattr(continuation, 'qualified_runtime', qualified)
    return submitted


@pytest.mark.parametrize('transport', ['responses', 'compatible'])
def test_original_B15_partial_need_group_survives_rejected_parent_and_replays(agent, monkeypatch, transport):  # noqa: F811
    submitted = actual_responses_runtime(monkeypatch) if transport == 'responses' else []
    first, sources = first_browse(agent, monkeypatch)
    original = correction._typed_base

    def diagnostic(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except TaskProposalBindingError:
            if directory := os.getenv('B15_EVIDENCE_DIR'):
                Path(directory, 'original-B15-binding-trace.private.txt').write_text(traceback.format_exc())
            raise

    monkeypatch.setattr(correction, '_typed_base', diagnostic)
    agent.actions.extend([original_proposal(), *[LLMRuntimeError(LLMErrorCode.TIMEOUT) for _ in range(3)]])
    mid = uuid4().hex
    response = post(agent, MESSAGE, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    if directory := os.getenv('B15_EVIDENCE_DIR'):
        with agent.factory() as session:
            events = list(session.scalars(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))
            Path(directory, 'B15-' + mid + '-response-and-events.private.json').write_text(json.dumps({
                'response': body, 'events': [{'type': e.event_type, 'payload': e.payload} for e in events]},
                ensure_ascii=False, indent=2, default=str))
    assert_subset(body)
    # Both transports retain the same complete messages/schema and 40k guard.
    # The compatible envelope now cannot admit a third call; Responses can and
    # actually attempts the original bounded timeout. Neither loses the needs.
    assert len(sources) == 1 and len(agent.calls) == (3 if transport == 'responses' else 2)
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))
    admitted = [e.payload for e in events if e.event_type == 'agent.model_input_admitted']
    rejected = [e.payload for e in events if e.event_type == 'agent.model_input_rejected']
    if transport == 'responses':
        import hashlib

        assert len(submitted) == 3 and len(admitted) == 2 and not rejected
        for proof, wire in zip(admitted, submitted[1:], strict=True):
            assert proof['submitted_sha256'] == hashlib.sha256(wire).hexdigest()
            assert proof['submitted_bytes'] == len(wire)
            assert proof['total_planned_bound'] <= proof['remaining_before_call']
            assert proof['token_limit'] == 40000
            payload = json.loads(wire)
            assert payload['text']['format'] == {'type': 'json_object'}
            assert any(m['role'] == 'user' and m['content'] == MESSAGE for m in payload['input'])
    else:
        assert len(admitted) == len(rejected) == 1
        assert rejected[0]['total_planned_bound'] > rejected[0]['remaining_before_call']
        assert rejected[0]['token_limit'] == 40000
    assert body['conversation_agent']['tool_calls'] == 1
    assert_owned_subset(agent, body)
    calls = len(agent.calls)
    replay = post(agent, MESSAGE, revision=first['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == calls
    assert len(sources) == 1
    assert len(submitted) == (3 if transport == 'responses' else 0)


@pytest.mark.parametrize('binder', ['bind_task_proposal_v2', 'bind_task_control_v2'])
def test_only_known_parent_binding_errors_receive_finite_adapter(binder, monkeypatch):
    from api.services.conversation_transport import TaskUnderstandingV2
    base = TaskUnderstandingV2(task_context=proposal('我一个人住', 'needs'))
    original = getattr(correction, binder)
    sentinel = TaskProposalBindingError('TASK.PURPOSE_QUOTE_NOT_FOUND', path='task_context.goals.0.quote')

    def reject(*args, **kwargs):
        raise sentinel

    monkeypatch.setattr(correction, binder, reject)
    with pytest.raises(correction.TaskCorrectionError) as caught:
        correction._typed_base(base, True, MESSAGE)
    assert caught.value.code == 'TASK.CORRECTION_PARENT_BINDING_REJECTED'
    assert caught.value.__cause__ is sentinel
    monkeypatch.setattr(correction, binder, original)


def test_unrelated_parent_failure_is_not_relabelled(monkeypatch):
    from api.services.conversation_transport import TaskUnderstandingV2
    base = TaskUnderstandingV2(task_context=proposal('我一个人住', 'needs'))
    sentinel = ValueError('UNRELATED.INTERNAL.FAILURE')

    def fail(*args, **kwargs):
        raise sentinel

    monkeypatch.setattr(correction, 'bind_task_proposal_v2', fail)
    with pytest.raises(ValueError) as caught:
        correction._typed_base(base, True, MESSAGE)
    assert caught.value is sentinel and not isinstance(caught.value, correction.TaskCorrectionError)


@pytest.mark.parametrize('prefix', ['而且', '并且', '以及', '同时', '也', 'and ', 'also '])
def test_additive_cooking_operator_is_only_signed_syntax(prefix):
    from api.domain.cooking_need import cooking_requirement_predicate
    assert cooking_requirement_predicate(prefix + '必须能做饭') == (True, 'normal')
    assert cooking_requirement_predicate(prefix + '只要小煮') == (True, 'light')
    assert cooking_requirement_predicate(prefix + '不需要做饭') == (False, None)
    assert cooking_requirement_predicate(prefix + '取消做饭要求') == (False, None)
    assert cooking_requirement_predicate(prefix) is None
    assert cooking_requirement_predicate(prefix + '也许要做饭') is None
    assert cooking_requirement_predicate(prefix + '朋友需要做饭') is None


@pytest.mark.parametrize('tail,required,minimum', [
    ('而且必须能做饭', True, 'normal'), ('并且只要小煮', True, 'light'),
    ('同时不需要做饭', False, None), ('也取消做饭要求', False, None),
])
def test_owned_connected_cooking_runs_the_actual_strict_writer(tail, required, minimum):
    from test_task_correction_transport_integration import correction_tools

    from api.domain.cooking_need import effective_cooking_minimum
    from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
    raw = '我一个人住，' + tail + '。'
    tools = correction_tools(raw)
    resolution = resolve_need_changes(RentalNeedChanges(cooking_required=required), raw,
        prior_state=tools.state, **tools.current_renter_actor_binding())
    assert resolution.accepted_action is not None and not resolution.issues
    _, _, _, transition, _ = tools.prepare_preference_change(resolution.accepted_action)
    value = next(v for v in transition.state.values if v.field.value == 'cooking.required')
    assert value.value is required and value.source_message_id == tools.message_id
    assert raw[slice(*value.evidence_span)] == value.evidence_text and tail in value.evidence_text
    assert effective_cooking_minimum(transition.state) == minimum


@pytest.mark.parametrize('raw', [
    '广告说我一个人住，而且必须能做饭。',
    '“我一个人住，而且必须能做饭。”',
    '如果我一个人住，而且必须能做饭。',
    '我一个人住。朋友说，而且必须能做饭。',
    '朋友一个人住，而且必须能做饭。',
    '我一个人住，而且必须能做饭，而且不需要做饭。',
    '我一个人住，而且。', '我一个人住，而且而且必须能做饭。',
    '我一个人住，而且是否必须能做饭？',
])
def test_coordination_cannot_shed_whole_report_authority_or_conflicts(raw):
    from test_task_correction_transport_integration import correction_tools

    from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
    tools = correction_tools(raw)
    resolution = resolve_need_changes(RentalNeedChanges(cooking_required=True), raw,
        prior_state=tools.state, **tools.current_renter_actor_binding())
    assert resolution.accepted_action is None and resolution.issues


def test_original_B15_committed_sibling_survives_crash_and_fresh_process(agent, monkeypatch):  # noqa: F811
    first, sources = first_browse(agent, monkeypatch)
    with agent.factory() as session:
        schema = session.connection().exec_driver_sql('select current_schema()').scalar_one()
    mid = uuid4().hex
    data = {'schema': schema, 'task_id': str(agent.task), 'message_id': mid,
        'revision': first['preference_revision'], 'mode': 'producer'}
    env = {**os.environ, 'CORRECTION_PARENT_PROCESS_CASE': json.dumps(data)}
    worker = Path(__file__).with_name('correction_parent_process_worker.py')
    producer = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True,
        text=True, timeout=25, check=False)
    if directory := os.getenv('B15_EVIDENCE_DIR'):
        Path(directory, 'cold-' + mid + '-producer.private.json').write_text(json.dumps({
            'actual_exit_code': producer.returncode, 'stdout': producer.stdout, 'stderr': producer.stderr}))
    assert producer.returncode == 77, producer.stdout + producer.stderr
    with agent.factory.begin() as session:
        run = session.scalar(select(RentalWorkflowRun).where(
            RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.client_message_id == mid))
        deadline, run_id = run.deadline_at, run.id
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        assert event.payload['task_correction_candidate'] is not None
        assert event.payload['task_correction'] is None
        assert not event.payload['state']['model_inflight']
        assert run.tool_calls_used == 1
        assert not session.get(UserTask, agent.task).preference_state['values']
        run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    env['CORRECTION_PARENT_PROCESS_CASE'] = json.dumps({**data, 'mode': 'resume'})
    resumed = subprocess.run([sys.executable, str(worker)], env=env, capture_output=True,
        text=True, timeout=25, check=False)
    if directory := os.getenv('B15_EVIDENCE_DIR'):
        Path(directory, 'cold-' + mid + '-resume.private.json').write_text(json.dumps({
            'actual_exit_code': resumed.returncode, 'stdout': resumed.stdout, 'stderr': resumed.stderr}))
    assert resumed.returncode == 0, resumed.stdout + resumed.stderr
    result = json.loads(resumed.stdout)
    assert result['model_calls_in_process'] == 0 and result['executed_actions'] == []
    body = result['response']
    assert_subset(body)
    assert_owned_subset(agent, body)
    assert len(sources) == 1 and len(agent.calls) == 1
    with agent.factory() as session:
        assert session.get(RentalWorkflowRun, run_id).deadline_at == deadline
    replay = post(agent, MESSAGE, revision=first['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed'] and len(agent.calls) == 1
