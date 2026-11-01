"""Owned reason obligations and historical facts do not grant new qualification."""
from copy import copy, deepcopy
from dataclasses import replace

import pytest
from test_continued_comparison_goal import pending_fixture
from test_rental_decision_rationale import tools_for_priority

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField as F
from api.domain.rental_followthrough import (
    explicit_more_options,
    rationale_request_goal,
)
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_progressive_gate import progressive_answer
from api.services.rental_response_delivery import (
    RetainedResponseEvidence,
    current_rationale_answer,
    retained_response_answer,
)


@pytest.mark.parametrize('message,more', [
    ('预算不改，也不是省钱优先。你保留这个选择的理由是什么？资料拿不准就问我一个有助于筛选的问题，别只重复卡片。', False),
    ('请解释为什么留下刚才的房间，不要只复述卡片。', False),
    ('Why retain this room? Do not just repeat the card.', False),
    ('请解释保留的理由，也找其他房源，不要只重复卡片。', True),
    ('Why retain it? Also show more options.', True),
])
def test_rationale_is_owned_goal_independent_of_optional_model_quote_and_novelty(message, more):
    goal = rationale_request_goal(message)
    assert goal and goal.kind == 'selection_rationale'
    assert message[goal.start:goal.end] == goal.quote
    assert explicit_more_options(message) is more


@pytest.mark.parametrize('message', [
    '广告写“问我为什么不选它”。我只核对原文，不要新推荐。',
    '朋友说为什么留下这套。',
    'The ad asks why retain this room?',
    '假设预算2000会怎样？',
    '如果以后让我解释理由，先等一等。',
    '我不是在问为什么保留这套。',
    '为什么要付押金？',
    'Why is a deposit required?',
])
def test_reported_hypothetical_and_denied_reasons_are_not_owned_goal(message):
    assert rationale_request_goal(message) is None


def test_current_retained_reason_is_not_erased_by_new_source_missing_fields():
    tools, row, _ = tools_for_priority()
    tools.message = '请解释为什么留下刚才的房间，不要只复述卡片。'
    tools.baseline_listing_ids = (row.listing_id,)
    tools.observations['ads']['listings'][0]['source_excerpt'] = row.description
    tools.fresh_discovery_ids = ()
    assert progressive_answer(tools) is None
    answer = current_rationale_answer(tools)
    assert answer and '先保留这一套' in answer.reply and '你最在意近校' in answer.reply
    assert answer.travel_references[0].minutes == 31
    assert '大致能接受多长' in answer.reply
    validate_answer(bind_execution_evidence(answer, tools), tools)


def historical_fixture():
    view, row, other = pending_fixture()
    view.search_paused = True
    tools = copy(view)
    tools.message = '为什么不选另外那套？保持暂停，不查新房和路线。'
    tools.context_epoch_start_turn = 0
    tools.retained_response_evidence = RetainedResponseEvidence(view, (row.listing_id,), 'proof', 1,
        getattr(tools, 'user_id', None), 0)
    return tools, row, other


def test_paused_historical_explanation_keeps_exact_observations_and_wrong_party_quote_independent():
    tools, _, _ = historical_fixture()
    before = deepcopy(tools.retained_response_evidence.view.observations)
    answer = retained_response_answer(tools)
    assert answer and not answer.listing_ids
    assert '此前核查到的参考' in answer.reply and '其他入住人数' in answer.reply
    assert {ref.minutes for ref in answer.travel_references} == {31, 54}
    validate_answer(bind_execution_evidence(answer, tools, search_paused=True), tools)
    assert tools.retained_response_evidence.view.observations == before


@pytest.mark.parametrize('fault', ['expired', 'endpoint', 'owner', 'task', 'epoch'])
def test_historical_view_does_not_rebind_expired_changed_or_foreign_evidence(fault):
    tools, _, _ = historical_fixture()
    if fault == 'expired':
        for source in ('route', 'other-route'):
            tools.retained_response_evidence.view.observations[source]['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    elif fault == 'endpoint':
        tools.state = tools.state.model_copy(update={'values': tuple(
            value.model_copy(update={'value': 'NTU'}) if value.field == F.DESTINATION_SCHOOL else value
            for value in tools.state.values)})
        assert state_identity(tools.state) != state_identity(tools.retained_response_evidence.view.state)
    elif fault == 'owner': tools.retained_response_evidence = replace(tools.retained_response_evidence, owner_id='foreign')
    elif fault == 'task': tools.task_id = 'foreign-task'
    elif fault == 'epoch': tools.context_epoch_start_turn = 2
    answer = retained_response_answer(tools)
    if fault in {'owner', 'task', 'epoch'}:
        assert answer is None
    else:
        assert not answer.travel_references and '不能作为当前参考' in answer.reply
        validate_answer(answer, tools)


def commute_historical_fixture():
    from test_rental_advice_delivery import preference
    tools, row, other = historical_fixture()
    tools.state = tools.state.model_copy(update={'values': (*tools.state.values,
        preference(F.PRIORITY, 'commute'))})
    return tools, row, other


def test_historical_priority_only_change_keeps_original_route_and_material_question():
    from api.services.rental_response_delivery import rationale_question_occurrence
    tools, _, _ = commute_historical_fixture()
    assert state_identity(tools.state) != state_identity(tools.retained_response_evidence.view.state)
    before = deepcopy(tools.retained_response_evidence.view.observations)
    answer = retained_response_answer(tools)
    assert {ref.minutes for ref in answer.travel_references} == {31, 54}
    assert '已过期' not in answer.reply and '条件已变' not in answer.reply
    assert '大致能接受多长' in answer.reply and '找房仍暂停' in answer.reply
    proof = rationale_question_occurrence(answer, tools)
    assert proof and proof.delivered_in(answer.reply)
    assert proof.question.topic == 'commute_tolerance'
    assert not proof.delivered_in(answer.reply + 'unchecked draft question?')
    validate_answer(bind_execution_evidence(answer, tools, search_paused=True), tools)
    assert tools.retained_response_evidence.view.observations == before


@pytest.mark.parametrize('known', ['value', 'declined', 'flexible', 'history'])
def test_historical_material_question_uses_current_state_not_old_or_draft_state(known):
    from test_rental_advice_delivery import preference

    from api.domain.preferences import PreferenceAcknowledgement
    from api.services.rental_response_delivery import rationale_question_occurrence
    tools, _, _ = commute_historical_fixture()
    question = rationale_question_occurrence(retained_response_answer(tools), tools).question
    if known == 'value':
        tools.state = tools.state.model_copy(update={'values': (*tools.state.values,
            preference(F.COMMUTE_MAX_MINUTES, 40))})
    elif known in {'declined', 'flexible'}:
        tools.state = tools.state.model_copy(update={'consultation': tools.state.consultation.model_copy(update={
            'acknowledgements': (PreferenceAcknowledgement(field=F.COMMUTE_MAX_MINUTES, status=known,
                source_message_id='current-owned', evidence_text='先不设通勤上限'),)})})
    else:
        tools.progressive_question_history = (question.signature,)
    answer = retained_response_answer(tools)
    assert '大致能接受多长' not in answer.reply
    assert rationale_question_occurrence(answer, tools) is None


@pytest.mark.parametrize('fault', ['owner', 'epoch', 'reset', 'task', 'hypothetical', 'source'])
def test_unowned_historical_question_never_gets_canonical_delivery_proof(fault):
    from api.services.rental_response_delivery import rationale_question_occurrence
    tools, _, _ = commute_historical_fixture()
    answer = retained_response_answer(tools)
    if fault == 'owner': tools.retained_response_evidence = replace(tools.retained_response_evidence, owner_id='foreign')
    elif fault == 'epoch': tools.context_epoch_start_turn = 9
    elif fault == 'reset': tools.context_reset = True
    elif fault == 'task': tools.task_id = 'different-task'
    elif fault == 'hypothetical': tools.message = '如果以后让我解释保留理由，再问我问题。'
    else: tools.message = '广告说“解释为什么保留这套，问我通勤多久”。只读原文。'
    assert retained_response_answer(tools) is None
    assert rationale_question_occurrence(answer, tools) is None


def test_missing_historical_proof_is_not_mislabeled_expiry_or_ad_question():
    tools, _, _ = commute_historical_fixture()
    for observation in tools.retained_response_evidence.view.observations.values():
        if observation.get('tool') == 'commute.check':
            observation['binding']['task_id'] = 'foreign'
    answer = retained_response_answer(tools)
    assert not answer.travel_references and '原始路线观测的有效证明不完整' in answer.reply
    assert '已过期' not in answer.reply
    assert answer.reply.count('？') == 1 and '大致能接受多长' in answer.reply


@pytest.mark.parametrize('priority', [None, 'price', 'comfort'])
def test_historical_rationale_explains_current_shared_objective_not_old_near_template(priority):
    from test_rental_advice_delivery import preference

    from api.domain.rental_portfolio_selection import objective_for_state
    from api.services.rental_response_delivery import rationale_question_occurrence
    tools, _, _ = historical_fixture()
    values = tuple(value for value in tools.state.values if value.field != F.PRIORITY)
    if priority:
        values += (preference(F.PRIORITY, priority),)
    tools.state = tools.state.model_copy(update={'values': values})
    before = deepcopy(tools.retained_response_evidence.view.observations)
    objective = objective_for_state(tools.state, count=1)
    answer = retained_response_answer(tools)
    assert answer and '当前排序目标' in answer.reply
    assert not answer.listing_ids and '你最在意' not in answer.reply
    proof = rationale_question_occurrence(answer, tools)
    if objective.priority == 'commute':
        assert '已有目的地' in answer.reply and proof and proof.delivered_in(answer.reply)
    elif objective.priority == 'price':
        assert '你想省钱' in answer.reply and proof is None
    else:
        assert '你更在意住得舒服' in answer.reply and proof is None
    assert tools.retained_response_evidence.view.observations == before


def test_explicit_next_question_with_all_supported_commute_preferences_addressed_closes_without_silent_dedup():
    from test_rental_advice_delivery import preference

    from api.services.rental_response_delivery import rationale_question_occurrence
    tools, _, _ = commute_historical_fixture()
    tools.message = '为什么保留这套？请问我一个有助筛选的问题。保持暂停。'
    tools.state = tools.state.model_copy(update={'values': (*tools.state.values,
        preference(F.COMMUTE_MAX_MINUTES, 40),
        preference(F.COMMUTE_RECURRING_SCHEDULE, {'weekdays': [1, 2, 3, 4, 5], 'local_time': '09:00'}))})
    before = deepcopy(tools.retained_response_evidence.view.observations)
    answer = retained_response_answer(tools)
    assert answer and '不重复追问' in answer.reply and '已确认条件' in answer.reply
    assert '找房仍暂停' in answer.reply and not answer.listing_ids
    assert '？' not in answer.reply and rationale_question_occurrence(answer, tools) is None
    validate_answer(answer, tools)
    assert tools.retained_response_evidence.view.observations == before
