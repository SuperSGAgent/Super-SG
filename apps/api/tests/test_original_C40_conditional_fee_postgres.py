"""Original three-turn M40 proposal chain, controlled I/O and isolated PG."""
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_C34_delivery_postgres import (
    runtime,
    sources,
    submit,
)
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import decision_evidence
from api.domain.rental_progressive import RentalTaskState
from api.persistence.models import (
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)
from api.services import conversation_tools
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools
from api.services.rental_task_lifecycle import CHECKPOINT_EVENT, restore_checkpoint

RAW = ('独享普通房。1人1200新币/月，2人1500新币/月。No smoking。'
    '电费另计，电费按实际用量计算。根据过往记录，正常使用约$30–$50/月。')


@pytest.mark.parametrize('native', [False, True])
@pytest.mark.parametrize('unsupported,explanation_pointer,source_shape', [
    (False, None, 'question'), (True, None, 'question'),
    (False, 'envelope', 'question'), (True, 'envelope', 'question'),
    (False, 'consequent', 'question'), (False, 'no_polite', 'question'),
    (False, 'clipped', 'question'), (False, 'envelope_period', 'question'),
    (False, 'consequent_period', 'question'),
    pytest.param(False, None, 'whole', id='base_condition_whole_supported'),
    pytest.param(True, None, 'whole', id='base_condition_whole_unsupported'),
    pytest.param(False, None, 'two_source', id='base_condition_two_source_supported'),
    pytest.param(True, None, 'two_source', id='base_condition_two_source_unsupported'),
])
def test_original_narrow_source_goal_answers_conditional_fees_or_stays_partial(agent, monkeypatch, native, unsupported, explanation_pointer, source_shape):  # noqa: F811
    runtime(agent, monkeypatch, native)
    calls, measured = sources(agent, monkeypatch, 2)
    inventory = conversation_tools.search_listings
    def with_fee_source(session, request, **kwargs):
        result = inventory(session, request, **kwargs)
        context = kwargs['assessment_context']
        rows = []
        for row in result.listings:
            row = row.model_copy(update={'description': RAW,
                'advisor_evidence': inspect_candidate(title=row.title, description=RAW, listing_type='room', metadata={})})
            rows.append(row.model_copy(update={'candidate_assessment': decision_evidence(row, context.state,
                reports=context.reports, owner_id=context.owner_id, task_id=context.task_id,
                context_epoch=context.context_epoch, catalog_revision=result.projection.catalog_revision)}))
        return result.model_copy(update={'listings': tuple(rows)})
    monkeypatch.setattr(conversation_tools, 'search_listings', with_fee_source)
    turns = json.loads((Path(__file__).parent / 'fixtures' / 'original_C40_M1_conditional_fee.json').read_text())
    first = submit(agent, turns[0])
    assert first['conversation_agent']['final_answer_valid'], first
    target = first['advisor']['candidate_ids'][0]
    second = submit(agent, turns[1], first, target=target)
    assert second['conversation_agent']['final_answer_valid'], second
    assert second['advisor']['candidate_ids'] == [target]
    with agent.factory() as session:
        entry_context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
    final = deepcopy(turns[2])
    if unsupported:
        final['message'] = final['message'].replace(
            '如果出现清洁费、押金或水电费，请区分已写明的金额和通常需要询问的项目',
            '如果广告出现押金，请回答三加五是多少')
    if source_shape != 'question':
        message = final['message']
        condition = message[message.index('如果'):message.index('。', message.index('如果'))]
        goals = final['proposals'][0]['proposal']['task_context']['goals']
        full_goal = deepcopy(goals[0])
        full_goal['quote'] = condition
        if source_shape == 'whole':
            goals[0] = full_goal
        else:
            goals.append(full_goal)
    explicit_explanation = explanation_pointer is not None
    if explicit_explanation:
        # Same full original message and scope; retain the valid extra goal.
        message = final['message']
        quote = message[message.index('如果'):message.index('。', message.index('如果'))]
        if not explanation_pointer.startswith('envelope'):
            quote = quote.split('，', 1)[1]
        if explanation_pointer == 'no_polite':
            quote = quote.removeprefix('请')
        if explanation_pointer == 'clipped':
            quote = '请区分已写明的金额'
        if explanation_pointer.endswith('_period'):
            quote += '。'
        final['proposals'][0]['proposal']['task_context']['goals'].append({
            'kind': 'explanation', 'actor': 'current_user', 'modality': 'request',
            'quote': quote, 'listing_ids': [target]})
    before = len(agent.calls), len(calls)
    mid = uuid4().hex
    body = submit(agent, final, second, target=target, mid=mid)
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == before[0] + 1 and calls[before[1]:] == ['listings.detail']
    assert not measured and body['advisor']['candidate_ids'] == [target]
    assert body['preference_state']['values'] == second['preference_state']['values']
    proof = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    assert len(proof['goals']) == (2 if source_shape == 'two_source' else 1) + int(explicit_explanation), proof
    assert all(g['status'] == ('partial' if unsupported else 'delivered')
        for g in proof['goals']), proof
    if explicit_explanation:
        assert proof['goals'][1]['status'] == ('partial' if unsupported else 'delivered'), proof
        if unsupported:
            assert 'validated_retained_explanation' in proof['goals'][1]['missing'], proof
    if unsupported:
        assert proof['status'] == 'partial', proof
        assert proof['goals'][0]['status'] == 'partial', proof
        assert 'complete_requested_source_questions' in proof['goals'][0]['missing'], proof
        assert '尚未答复' in body['reply'] and '押金：' not in body['reply']
    else:
        assert proof['status'] == 'delivered' and not proof['pending_goal_obligations'], proof
        assert '电费：广告文本已写' in body['reply'] and '不是固定总价' in body['reply']
        for label in ['押金', '清洁费', '水费']:
            assert label + '：本轮读到的广告文本未明确' in body['reply']
        assert '通常待询问的项目' in body['reply'] and '本轮没有联系任何人' in body['reply']
    def persisted(session):
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id']).order_by(RentalWorkflowEvent.sequence)))
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id']).order_by(RentalWorkflowToolRun.id)))
        return ([(str(e.id), e.event_type, deepcopy(e.payload)) for e in events],
            [(str(t.id), t.status, deepcopy(t.result)) for t in tools])
    with agent.factory() as session:
        saved = persisted(session)
        checkpoint = next(payload for _, name, payload in reversed(saved[0]) if name == CHECKPOINT_EVENT)
        completion = next(payload for _, name, payload in saved[0] if name == 'agent.task_completion')
        state = RentalTaskState.model_validate(checkpoint['state'])
        assert [g.model_dump(mode='json') for g in state.completion] == proof['goals'] == completion['goals']
        assert state.completion[0].status == ('partial' if unsupported else 'delivered')
        if unsupported:
            assert 'complete_requested_source_questions' in state.completion[0].missing
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        # Fresh owned tools restore the actual committed checkpoint and source
        # ledger; this is not merely a reload of the preference JSON.
        fresh = ConversationTools(entry_context, message=final['message'], message_id=mid,
            user_id=USER_ID, task_id=agent.task, task_protocol='rental-task-context-v2', allow_commute=True)
        run = session.get(RentalWorkflowRun, body['workflow_run_id'])
        assert restore_checkpoint(session, None, run, fresh)
        assert fresh.task_state.completion == state.completion
        assert len(agent.calls) == before[0] + 1 and calls[before[1]:] == ['listings.detail']
    replay = post(agent, final['message'], revision=second['preference_state']['revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert {k: v for k, v in replay.json().items() if k != 'replayed'} == {
        k: v for k, v in body.items() if k != 'replayed'}
    with agent.factory() as session:
        assert persisted(session) == saved  # No new events, tools or fake delivered checkpoint.
    assert len(agent.calls) == before[0] + 1 and calls[before[1]:] == ['listings.detail']
