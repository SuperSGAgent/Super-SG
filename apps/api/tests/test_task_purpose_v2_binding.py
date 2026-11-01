"""Exact owned occurrences and compatible additions, never inferred authority."""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from api.domain.conversation_agent import SearchHomes
from api.domain.rental_progressive import (
    RentalTaskContext,
    RentalTaskContextV2,
    RentalTaskProposalV2,
    RentalTaskState,
    RentalWorkNode,
    bind_task_proposal_v2,
    task_goal_id,
)


def state(**changes):
    return RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner', task_id='task',
        run_id='run', message_id='message', epoch=7, base_revision=3, **changes)


def owned(value):
    return {k: getattr(value, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')}


def proposal(quote, kind='personal_comparison', **extra):
    return {'version': 'rental-task-context-v2', 'goals': [
        {'kind': kind, 'actor': 'current_user', 'modality': 'request', 'quote': quote, **extra}]}


def accept(value, purpose, message, **kwargs):
    return value.accept_purpose(purpose, message=message, owned_ids=('a', 'b'), owned_context=owned(value), **kwargs)


@pytest.mark.parametrize('quote', ['是否可以帮我找两个房间？', '能不能帮我找两个合适选择？',
    '如果你方便，请帮我找两个房间。', '不要只挑最便宜，请帮我找两个房间。'])
def test_natural_current_questions_remain_bindable(quote):
    got = bind_task_proposal_v2(proposal(quote), message=quote)
    assert got.goals[0].span == (0, len(quote))
    assert accept(state(), got, quote).purpose == got


@pytest.mark.parametrize('message,quote', [
    ('广告说：“请帮我找两个房间”。', '请帮我找两个房间'),
    ('The ad asks: please find two rooms.', 'please find two rooms'),
    ('假设我是一个人住，预算1000。', '我是一个人住'),
    ('不要帮我找房。', '帮我找房'),
])
def test_exact_reported_hypothetical_or_denied_occurrence_is_not_authority(message, quote):
    with pytest.raises(ValueError, match='TASK.PURPOSE_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2(proposal(quote), message=message)


def test_repeated_quote_requires_occurrence_and_cannot_borrow_real_occurrence():
    quote = '请帮我找两个房间'
    message = f'广告说：“{quote}”。{quote}。'
    with pytest.raises(ValueError, match='AMBIGUOUS_PURPOSE_OCCURRENCE'):
        bind_task_proposal_v2(proposal(quote), message=message)
    with pytest.raises(ValueError, match='PURPOSE_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2(proposal(quote, occurrence=0), message=message)
    actual = bind_task_proposal_v2(proposal(quote, occurrence=1), message=message)
    assert actual.goals[0].span == (message.rindex(quote), message.rindex(quote) + len(quote))
    with pytest.raises(ValueError, match='OCCURRENCE_OUT_OF_RANGE'):
        bind_task_proposal_v2(proposal(quote, occurrence=2), message=message)


def test_no_span_paraphrase_normalization_or_needs_cardinality_repair():
    for extra in ({'span': [0, 4]}, {'requested_count': 2}, {'display_count': 2}, {'comparison_count': 4}):
        with pytest.raises(ValidationError):
            RentalTaskProposalV2.model_validate(proposal('一个人住', 'needs', **extra))
    for quote in ['一人住', '一个人 住']:
        with pytest.raises(ValueError, match='QUOTE_NOT_FOUND'):
            bind_task_proposal_v2(proposal(quote, 'needs'), message='一个人住')
    legacy = RentalTaskContext(version='rental-task-context-v1', goals=({'kind': 'needs',
        'actor': 'current_user', 'modality': 'statement', 'quote': '一个人住', 'span': (1, 5)},))
    old = RentalTaskState(owner_id='owner', task_id='task', run_id='run', message_id='message', epoch=7, base_revision=3)
    with pytest.raises(ValueError, match='UNACCEPTED_PURPOSE'):
        old.accept_purpose(legacy, message='一个人住', owned_ids=())


def test_same_message_extension_preserves_stable_goals_commits_and_spent_budgets():
    message = '一个人住。请帮我找两个房间。'
    first = bind_task_proposal_v2(proposal('一个人住', 'needs'), message=message)
    node = RentalWorkNode(node_id='committed', tool='preferences.propose', parameters_sha256='a'*64,
        status='succeeded', source_id='source-1', tool_run_id='tool-1')
    initial = state(nodes=(node,), model_calls=1, total_tokens=222)
    saved = accept(initial, first, message)
    key = task_goal_id(saved, saved.purpose.goals[0])
    second = bind_task_proposal_v2(proposal('请帮我找两个房间', requested_count=2), message=message)
    merged = accept(saved, second, message)
    assert len(merged.purpose.goals) == 2
    assert task_goal_id(merged, merged.purpose.goals[0]) == key
    assert merged.nodes == (node,) and merged.model_calls == 1 and merged.total_tokens == 222
    repeated = second.model_copy(update={'goals': tuple(reversed(merged.purpose.goals))})
    assert accept(merged, repeated, message) == merged
    changed = second.model_copy(update={'goals': (second.goals[0].model_copy(update={'requested_count': 1}),)})
    with pytest.raises(ValueError, match='CONTRADICTORY_PURPOSE'):
        accept(merged, changed, message)


@pytest.mark.parametrize('field,wrong', [('owner_id', 'other'), ('task_id', 'other'), ('message_id', 'old'), ('epoch', 6)])
def test_foreign_owned_context_cannot_add_goals(field, wrong):
    current = state(); context = {**owned(current), field: wrong}
    got = bind_task_proposal_v2(proposal('一个人住', 'needs'), message='一个人住')
    with pytest.raises(ValueError, match='PURPOSE_CONTEXT_NOT_OWNED'):
        current.accept_purpose(got, message='一个人住', owned_ids=(), owned_context=context)


def test_source_scope_is_bound_separately_and_never_upgrades_to_personal_or_widens():
    message = '请读刚才广告。再帮我找两个房间。'
    purpose = bind_task_proposal_v2(proposal('请读刚才广告', 'source_inspection', listing_ids=['a']), message=message)
    with pytest.raises(ValueError, match='SOURCE_SELECTOR_NOT_BOUND'):
        accept(state(), purpose, message)
    source = accept(state(), purpose, message, source_scope_ids=('a',))
    personal = bind_task_proposal_v2(proposal('再帮我找两个房间'), message=message)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_CANNOT_BECOME_PERSONAL'):
        accept(source, personal, message, source_scope_ids=('a',))
    wider = purpose.model_copy(update={'goals': (purpose.goals[0].model_copy(update={'listing_ids': ('a', 'b')}),)})
    with pytest.raises(ValueError, match='SOURCE_SCOPE_CANNOT_EXPAND'):
        accept(source, wider, message, source_scope_ids=('a', 'b'))
    foreign = purpose.model_copy(update={'goals': (purpose.goals[0].model_copy(update={'listing_ids': ('foreign',)}),)})
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_OWNED'):
        accept(state(), foreign, message, source_scope_ids=('foreign',))


def test_same_turn_extension_cannot_resume_an_accepted_pause():
    message = '一个人住，先暂停找房。继续找房。'
    raw = proposal('一个人住', 'needs')
    raw.update(control='pause', control_quote='先暂停找房')
    paused = accept(state(), bind_task_proposal_v2(raw, message=message), message)
    resume = deepcopy(raw); resume.update(control='resume', control_quote='继续找房')
    with pytest.raises(ValueError, match='PAUSE_CANNOT_BE_REVOKED_BY_EXTENSION|CONTROL_NOT_CURRENT_USER_REQUEST'):
        accept(paused, bind_task_proposal_v2(resume, message=message), message)
    repeated = bind_task_proposal_v2(proposal('一个人住', 'needs'), message=message)
    assert accept(paused, repeated, message).search_paused


def test_actions_and_blockers_are_proposals_not_permissions_and_survive_json():
    current = state(model_calls=1, total_tokens=42).request_actions((SearchHomes(tool='listings.search'),))
    current = current.request_actions((SearchHomes(tool='listings.search'),)).set_execution_blockers(('TASK.UPDATE_PENDING', 'TASK.UPDATE_PENDING'))
    assert len(current.proposed_actions) == 1 and current.nodes == ()
    assert current.execution_blockers == ('TASK.UPDATE_PENDING',)
    restored = RentalTaskState.model_validate_json(current.model_dump_json())
    assert restored == current and restored.total_tokens == 42
    with pytest.raises(ValidationError):
        current.request_actions(({'tool': 'sql', 'query': 'anything'},))
    old = current.model_dump(); old['version'] = 'rental-task-checkpoint-v1'
    with pytest.raises(ValidationError, match='V2_WORK_IN_LEGACY_CHECKPOINT'):
        RentalTaskState.model_validate(old)


def test_committed_node_can_gain_goal_links_but_never_new_result_or_lost_links():
    node = RentalWorkNode(node_id='n', tool='listings.search', parameters_sha256='a'*64,
        status='succeeded', tool_run_id='t', source_id='source-1', goal_ids=('first',))
    original = state(nodes=(node,))
    linked = original.observe_node(node.model_copy(update={'goal_ids': ('first', 'second')}))
    assert linked.nodes[0].tool_run_id == 't'
    for updates in ({'source_id': 'source-2'}, {'goal_ids': ()}, {'status': 'reserved'}):
        with pytest.raises(ValueError, match='COMMITTED_RESULT_CANNOT_BE_REPLACED'):
            linked.observe_node(node.model_copy(update=updates))


def test_v1_context_never_silently_upgrades_to_v2_checkpoint():
    legacy = RentalTaskContext(version='rental-task-context-v1', goals=({'kind': 'needs', 'actor': 'current_user',
        'modality': 'statement', 'quote': '一个人住', 'span': (0, 4)},))
    with pytest.raises(ValueError, match='PROTOCOL_CONTEXT_MISMATCH'):
        state().accept_purpose(legacy, message='一个人住', owned_ids=())
    with pytest.raises(ValidationError, match='PROTOCOL_CONTEXT_MISMATCH'):
        RentalTaskState.model_validate({**state().model_dump(), 'purpose': legacy.model_dump()})
    assert RentalTaskContextV2.model_json_schema()['properties']['version']['const'] == 'rental-task-context-v2'


def test_initial_explicit_current_resume_can_release_inherited_pause_without_extension():
    message = '一个人住。继续找房。'
    raw = proposal('一个人住', 'needs'); raw.update(control='resume', control_quote='继续找房')
    got = accept(state(search_paused=True), bind_task_proposal_v2(raw, message=message), message)
    assert not got.search_paused


def test_canonical_v2_control_cannot_borrow_a_real_resume_from_quoted_occurrence():
    message = '一个人住。广告说：“继续找房”。继续找房。'
    raw = proposal('一个人住', 'needs'); raw.update(control='resume', control_quote='继续找房', control_occurrence=1)
    correct = bind_task_proposal_v2(raw, message=message)
    quote_start = message.index('继续找房')
    forged = correct.model_copy(update={'control_span': (quote_start, quote_start + 4)})
    with pytest.raises(ValueError, match='CONTROL_NOT_CURRENT_USER_REQUEST'):
        accept(state(search_paused=True), forged, message)


def test_equivalent_source_subject_order_and_accepted_modality_repeat_do_not_churn_goal():
    message = '请比较刚才两间的窗户和空调。'
    raw = proposal(message, 'owned_comparison', listing_ids=['a', 'b'], requested_facets=['window', 'air_conditioning'])
    canonical = bind_task_proposal_v2(raw, message=message)
    original = accept(state(), canonical, message, source_scope_ids=('a', 'b'))
    repeated_goal = canonical.goals[0].model_copy(update={'listing_ids': ('b', 'a'),
        'requested_facets': ('air_conditioning', 'window'), 'modality': 'statement'})
    repeated = canonical.model_copy(update={'goals': (repeated_goal,)})
    assert task_goal_id(original, repeated_goal) == task_goal_id(original, canonical.goals[0])
    assert accept(original, repeated, message, source_scope_ids=('a', 'b')) == original
