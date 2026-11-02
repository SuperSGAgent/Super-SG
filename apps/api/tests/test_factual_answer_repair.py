"""Presentation repair proofs never grant source, planner or update authority."""
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from test_core38_answer_price_scope import factual_tools
from test_core42_saved_budget_acknowledgement import with_budget
from test_factual_answer_repair_postgres import unsupported_first_and_saved

from api.domain.conversation_agent import AgentStep
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_context import ConversationContext
from api.services.conversation_tools import ConversationTools
from api.services.rental_factual_review import (
    prepare_factual_review,
    restore_factual_review,
    review_wire_value,
    validate_review_context,
)
from api.services.rental_price_validation import validate_advertised_monthly_prices


def test_independently_marked_review_fixture_is_genuinely_unsupported_offer():
    first, _ = unsupported_first_and_saved()
    assert first['scope'].startswith('INDEPENDENT_SYNTHETIC_UNSUPPORTED_OFFER')
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(AgentStep(action='answer', reply=first['reply']),
            with_budget(factual_tools(), 2100))


def prepared():
    tools = with_budget(factual_tools(), 2100)
    tools.original = tools.state
    tools.task_state = tools.task_state.model_copy(update={'model_calls': 1})
    first, _ = unsupported_first_and_saved()
    proof = {'status': 'partial', 'scope': ['factual'],
        'delivery_rejection': {'code': first['code'], 'stage': 'task_finalizer'}}
    record = prepare_factual_review(tools, AgentStep(action='answer', reply=first['reply']), proof)
    assert record is not None
    tools.task_state = tools.task_state.model_copy(update={'factual_review_attempted': True})
    return tools, record


def test_record_retains_original_draft_and_first_rejection_without_rewriting_it():
    tools, record = prepared()
    first, _ = unsupported_first_and_saved()
    before = deepcopy(record)
    assert validate_review_context(tools, record) == record
    restore_factual_review(tools, record)
    assert tools._factual_review_record == before
    assert record['draft']['reply'] == first['reply']
    assert record['first_completion']['delivery_rejection']['code'] == first['code']


@pytest.mark.parametrize('field,value', [
    ('owner_id', 'another-owner'), ('task_id', 'another-task'), ('run_id', 'another-run'),
    ('message_id', 'another-message'), ('epoch', 2), ('base_revision', 2),
    ('search_paused', False),
])
def test_changed_owned_execution_context_cannot_reuse_review(field, value):
    tools, record = prepared()
    tools.task_state = tools.task_state.model_copy(update={field: value})
    # The shared actor-ownership fence may reject before the local review fence.
    with pytest.raises(ValueError):
        restore_factual_review(tools, record)


def test_changed_accepted_needs_or_message_cannot_reuse_review():
    tools, record = prepared()
    tools.state = with_budget(factual_tools(), 2400).state
    with pytest.raises(ValueError):
        restore_factual_review(tools, record)
    tools, record = prepared()
    tools.message += '新请求'
    with pytest.raises(ValueError):
        restore_factual_review(tools, record)


@pytest.mark.parametrize('record_change', [
    {'version': 'unknown'}, {'code': 'UNKNOWN'}, {'code': []},
    {'draft': {'action': 'tools', 'calls': []}},
    {'model_calls_before_review': True}, {'model_calls_before_review': 0},
    {'first_completion': {}}, {'extra': 'not admitted'},
])
def test_corrupt_record_cannot_become_a_new_answer_request(record_change):
    tools, record = prepared()
    record.update(record_change)
    with pytest.raises(ValueError):
        restore_factual_review(tools, record)


def test_missing_attempt_record_and_unexpected_record_fail_closed():
    tools, record = prepared()
    with pytest.raises(ValueError):
        restore_factual_review(tools, None)
    tools.task_state = tools.task_state.model_copy(update={'factual_review_attempted': False})
    with pytest.raises(ValueError):
        restore_factual_review(tools, record)
    restore_factual_review(tools, None)  # Old checkpoint: no invented review.


@pytest.mark.parametrize('field,value', [
    ('factual_review_attempted', True), ('model_inflight', True),
    ('model_token_reservation', 100),
])
def test_preparation_cannot_repeat_or_replace_uncertain_reserved_work(field, value):
    tools, record = prepared()
    tools.task_state = tools.task_state.model_copy(update={'factual_review_attempted': False, field: value})
    assert prepare_factual_review(tools, AgentStep.model_validate(record['draft']), record['first_completion']) is None


@pytest.mark.parametrize('key,value', [
    ('changes', {}), ('task_context', None), ('listing_ids', []), ('citations', []),
    ('calls', []), ('place', None), ('journey', None), ('control', 'unchanged'),
])
@pytest.mark.parametrize('native', [False, True])
def test_even_empty_state_or_source_fields_are_not_answer_only(key, value, native):
    raw = {'reply': '只说明假设，不修改需求。', key: value}
    if native:
        raw = {'tool_calls': [{'function': {'name': 'respond', 'arguments': json.dumps(raw)}}]}
    with pytest.raises(ValueError):
        review_wire_value(SimpleNamespace(content=json.dumps(raw)), native=native)


@pytest.mark.parametrize('raw', [
    {'tool_calls': []}, {'tool_calls': [None]},
    {'tool_calls': [{'function': {'name': 'understand_task', 'arguments': '{}'}}]},
    {'tool_calls': [{'function': {'name': 'respond', 'arguments': '{}'}}] * 2},
    {'tool_calls': [{'function': {'name': 'respond', 'arguments': {}}}]},
])
def test_native_review_cannot_request_understanding_or_multiple_tools(raw):
    with pytest.raises(ValueError):
        review_wire_value(SimpleNamespace(content=json.dumps(raw)), native=True)


def test_pre_reservation_owned_checkpoint_restores_same_draft_and_budget():
    tools, record = prepared()
    tools._factual_review_record = record
    run = SimpleNamespace(id=UUID(tools.task_state.run_id),
        deadline_at=datetime.now(UTC) + timedelta(seconds=40), tool_calls_used=0)
    saved = []
    lifecycle.checkpoint(None, SimpleNamespace(append_event=lambda run, name, payload: saved.append(payload)),
        run, tools, reason='factual_answer_review_prepared')
    fresh = ConversationTools(ConversationContext(preferences=tools.original), message=tools.message,
        message_id=tools.message_id, user_id=tools.user_id, task_id=tools.task_id,
        task_protocol='rental-task-context-v2')
    session = SimpleNamespace(scalar=lambda query: SimpleNamespace(payload=saved[-1]), scalars=lambda query: [])
    assert lifecycle.restore_checkpoint(session, None, run, fresh)
    assert fresh.state == tools.state
    assert fresh._factual_review_record == record
    assert fresh.task_state.model_calls == 1 and fresh.task_state.factual_review_attempted


@pytest.mark.parametrize('case', ['finished_attempt', 'inflight', 'missing_record', 'deadline', 'calls', 'tokens'])
def test_restored_or_exhausted_review_does_not_start_provider_or_compiler(case):
    tools, record = prepared()
    tools._factual_review_record = record
    deadline = datetime.now(UTC) + timedelta(seconds=40)
    max_calls, token_limit = 4, 40000
    if case == 'finished_attempt':
        tools.task_state = tools.task_state.model_copy(update={'model_calls': 2})
    elif case == 'inflight':
        tools.task_state = tools.task_state.model_copy(update={'model_calls': 2, 'model_inflight': True})
    elif case == 'missing_record':
        del tools._factual_review_record
    elif case == 'deadline':
        deadline = datetime.now(UTC) - timedelta(seconds=1)
    elif case == 'calls':
        max_calls = 1
    else:
        tools.task_state = tools.task_state.model_copy(update={'total_tokens': 40000})
    errors, draft, _, failed = lifecycle.run_v2_cycle(tools=tools,
        context=ConversationContext(preferences=tools.original), session_factory=None, runtime=None,
        release=SimpleNamespace(primary=SimpleNamespace(model='NO_PROVIDER')), native=False,
        user_id=tools.user_id, task_id=tools.task_id, message_id=tools.message_id,
        message=tools.message, run_id=tools.task_state.run_id, lease_owner='owner',
        permissions=(), deadline=deadline, max_tools=4, max_calls=max_calls, token_limit=token_limit)
    assert draft is None
    if case in {'finished_attempt', 'inflight', 'missing_record'}:
        assert failed and errors
    assert tools.task_state.factual_review_attempted


def test_nonexecutable_retained_history_is_preserved_not_promoted():
    from api.domain.rental_owned_goals import OwnedGoalContinuationRef
    from api.services.rental_active_goals import active_goals
    tools, record = prepared()
    ref = OwnedGoalContinuationRef(owner_id='owner', task_id=str(tools.task_id), epoch=0,
        run_id='earlier-run', message_id='earlier-message', turn_sequence=1,
        checkpoint_sequence=1, checkpoint_sha256='0' * 64, goal_index=0, goal_id='1' * 64)
    tools.task_state = tools.task_state.model_copy(update={'factual_review_attempted': False,
        'continued_work': (ref,)})
    review = prepare_factual_review(tools, AgentStep.model_validate(record['draft']), record['first_completion'])
    assert review is not None
    tools.task_state = tools.task_state.model_copy(update={'factual_review_attempted': True})
    validate_review_context(tools, review)
    assert tools.task_state.continued_work == (ref,) and ref.activation is None
    assert {goal.kind for goal in active_goals(tools)} == {'factual'}
    assert tools.task_state.search_paused  # No implicit resume or new permission.
