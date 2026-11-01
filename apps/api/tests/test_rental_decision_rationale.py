"""Independent source gold: useful reasons, not unsupported variant upgrades."""
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from test_rental_advice_delivery import fixture, preference

from api.commute.answer_validation import validate_travel_answer
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceAcknowledgement, PreferenceStrength
from api.domain.preferences import PreferenceField as F
from api.domain.rental_decision import RentalCondition
from api.services.rental_advice_delivery import (
    is_canonical_source_advice,
    source_advice_question_occurrence,
    source_bound_advice,
)

GOLD = json.loads((Path(__file__).parent/'fixtures/rental_rationale_gold.json').read_text())


def tools_for_priority(priority='commute'):
    tools, row, decision = fixture(quote=GOLD['description'], offer_quote=GOLD['comparable_quote'])
    tools.message = GOLD['user_message']
    tools.state = tools.state.model_copy(update={'values':(*tools.state.values,
        preference(F.PRIORITY, priority).model_copy(update={'strength':PreferenceStrength.SOFT}))})
    tools.original = tools.state
    tools.search_identity = state_identity(tools.state)
    tools.observations['route']['preference_identity'] = tools.search_identity
    tools.observations['route']['route']['itineraries'][0]['total_seconds'] = GOLD['reference_minutes']*60
    tools.observations['route']['destination_reference']['address'] = '21 Lower Kent Ridge Road'
    return tools, row, decision


def test_actual_single_verified_room_explains_retention_without_variant_upgrade_or_nearest_claim():
    tools, row, _ = tools_for_priority()
    before = deepcopy((tools.state,tools.observations))
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer and '先保留这一套' in answer.reply
    assert '你最在意近校' in answer.reply
    assert '租金符合你目前的人数和预算' in answer.reply
    assert '还没有另一套' in answer.reply and '不能说它最近或最好' in answer.reply
    assert '普通房：广告月租S$980' not in answer.reply and 'S$1180' not in answer.reply
    assert '房间更大' not in answer.reply and '最值得看' not in answer.reply
    assert len(answer.travel_references) == 1 and answer.travel_references[0].minutes == 31
    validate_travel_answer(answer, tools, identity=tools.search_identity)
    assert is_canonical_source_advice(answer,tools)
    assert (tools.state,tools.observations) == before
    proof = source_advice_question_occurrence(answer,tools)
    assert proof and proof.delivered_in(answer.reply)
    assert answer.reply.index('先保留') < proof.reply_start
    assert proof.question.optional and proof.question.topic == 'commute_tolerance'
    assert not proof.delivered_in(answer.reply.replace('近校优先','低价优先'))


@pytest.mark.parametrize('reason',['accepted','declined','flexible','history'])
def test_optional_tolerance_question_never_overrides_known_or_declined_preference(reason):
    tools,row,_ = tools_for_priority()
    if reason=='accepted':
        tools.state=tools.state.model_copy(update={'values':(*tools.state.values,preference(F.COMMUTE_MAX_MINUTES,40))})
        tools.original=tools.state;tools.search_identity=state_identity(tools.state)
        tools.observations['route']['preference_identity']=tools.search_identity
    elif reason in {'declined','flexible'}:
        tools.state=tools.state.model_copy(update={'consultation':tools.state.consultation.model_copy(update={
            'acknowledgements':(PreferenceAcknowledgement(field=F.COMMUTE_MAX_MINUTES,status=reason,
                source_message_id='owned',evidence_text='先不设通勤上限'),)})})
        tools.original=tools.state;tools.search_identity=state_identity(tools.state)
        tools.observations['route']['preference_identity']=tools.search_identity
    else:
        first=source_bound_advice(tools,listing_ids=(row.listing_id,))
        tools.progressive_question_history=(source_advice_question_occurrence(first,tools).question.signature,)
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert answer and '先保留这一套' in answer.reply
    assert source_advice_question_occurrence(answer,tools) is None
    assert '大致能接受多长' not in answer.reply


def add_observed_other(tools,row,decision,*,measured=True):
    other=row.model_copy(update={'listing_id':uuid4(),'observation_id':uuid4()})
    tools.search_result=tools.search_result.model_copy(update={'total':2,'listings':(row,other)})
    tools.observed_listing_ids.add(other.listing_id)
    tools.source_listing_ids['ads'].add(other.listing_id)
    tools.observations['ads']['listings'].append({'listing_id':str(other.listing_id),
        'observation_id':str(other.observation_id),'description':other.description})
    tools.decision=lambda candidate:decision.model_copy(update={'listing_id':str(candidate.listing_id),
        'observation_id':str(candidate.observation_id)})
    if measured:
        route=deepcopy(tools.observations['route'])
        route['listing']={'listing_id':str(other.listing_id),'observation_id':str(other.observation_id)}
        route['binding'].update(listing_id=str(other.listing_id),observation_id=str(other.observation_id))
        route['route']['itineraries'][0]['total_seconds']=20*60
        tools.observations['other-route']=route
        tools.sources['other-route']={'tool':'commute.check'}
        tools.source_listing_ids['other-route']={other.listing_id}
    return other


def test_selected_one_is_not_misrepresented_as_only_evidenced_option():
    tools,row,d=tools_for_priority();add_observed_other(tools,row,d)
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert answer and '这次只列了其中一套' in answer.reply
    assert '依据的只有这一项' not in answer.reply
    assert answer.listing_ids==(row.listing_id,)
    assert source_advice_question_occurrence(answer,tools) is None


def test_two_same_scenario_options_explain_commute_priority_without_new_numeric_claims():
    tools,row,d=tools_for_priority();other=add_observed_other(tools,row,d)
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,other.listing_id))
    assert answer and '第2项行程较短，更贴近你近校优先' in answer.reply
    assert len(answer.travel_references)==2
    assert source_advice_question_occurrence(answer,tools) is None
    validate_travel_answer(answer,tools,identity=tools.search_identity)


def test_different_campus_reference_never_supports_a_shorter_or_nearest_conclusion():
    tools,row,d=tools_for_priority();other=add_observed_other(tools,row,d)
    tools.observations['other-route']['destination_reference']['address']='different campus entrance'
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,other.listing_id))
    assert answer and '第2项行程较短，更贴近' not in answer.reply
    assert source_advice_question_occurrence(answer,tools)


def test_exposed_unmeasured_alternative_is_unknown_not_worse_or_implicitly_selected():
    tools,row,d=tools_for_priority();add_observed_other(tools,row,d,measured=False)
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert answer and '下一步先核实其他线索' in answer.reply
    assert '资料没写清不等于房间更差' in answer.reply
    assert answer.listing_ids==(row.listing_id,)
    assert len(answer.travel_references)==1


def test_price_or_comfort_priority_is_explained_without_unasked_threshold_or_price_quality_proxy():
    for priority, expected in [('price','你想省钱'),('comfort','贵不一定更好')]:
        tools,row,_=tools_for_priority(priority)
        answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
        assert answer and expected in answer.reply
        assert source_advice_question_occurrence(answer,tools) is None


def test_noncanonical_question_claim_has_no_server_occurrence_proof():
    tools,row,_=tools_for_priority()
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    altered=answer.model_copy(update={'reply':answer.reply+'已为你设为通勤上限。'})
    assert source_advice_question_occurrence(altered,tools) is None


def test_concrete_reasons_require_accepted_need_passed_condition_and_current_literal_quote():
    from api.domain.rental_candidate_evidence import inspect_candidate
    from api.domain.rental_decision import decision_evidence

    tools,row,d=tools_for_priority()
    tools.state=tools.state.model_copy(update={'values':(*tools.state.values,
        preference(F.LANDLORD_RESIDENT_ACCEPTED,False),preference(F.COOKING_REQUIRED,True))})
    tools.original=tools.state;tools.search_identity=state_identity(tools.state)
    tools.observations['route']['preference_identity']=tools.search_identity
    # Preserve original GOLD: no cooking permission is actually stated, so its
    # genuine owner match alone cannot make the whole hard-cooking request fit.
    original = decision_evidence(row, tools.state)
    assert any(c.topic == 'landlord_resident' and c.result_basis == 'source_predicate_match'
        for c in original.conditions)
    assert original.eligibility == 'needs_clarification'
    tools.decision = lambda _: original
    assert source_bound_advice(tools, listing_ids=(row.listing_id,)) is None
    # A separate synthetic complete source tests the positive reason contract;
    # the frozen raw GOLD file is not edited or reinterpreted.
    description = row.description + ' 可以正常做饭。'
    row = row.model_copy(update={'description': description,
        'advisor_evidence': inspect_candidate(title=row.title, description=description,
            listing_type='room', metadata={})})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row,)})
    d = decision_evidence(row, tools.state)
    assert d.eligibility == 'eligible'
    owner = next(c for c in d.conditions if c.topic == 'landlord_resident'
        and c.result_basis == 'source_predicate_match')
    tools.decision = lambda _: d
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    introduction=answer.reply.split('房源信息：')[0]
    assert '无屋主同住' in introduction and '不与屋主同住' in introduction
    assert '可煮' not in introduction
    assert answer.reply.count('无屋主同住')==1  # no repeated source-rule paragraph
    # An asserted match cannot repair a fabricated field/span/reference.
    cooking=RentalCondition(topic='cooking',outcome='pass',result_basis='source_predicate_match',
        field='cooking',quote='可煮',reference=owner.reference)
    tools.decision=lambda _:d.model_copy(update={'conditions':(owner,cooking)})
    unproven=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert unproven is not None
    assert '可煮' not in unproven.reply.split('房源信息：')[0]
    tools.decision=lambda _:d.model_copy(update={'conditions':(owner.model_copy(update={'outcome':'needs_source'}),)})
    unchanged=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert unchanged is None or '无屋主同住' not in unchanged.reply.split('房源信息：')[0]


@pytest.mark.parametrize('destination', [F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT])
@pytest.mark.parametrize('priority', [None, 'commute', 'price', 'comfort', 'balanced', 'overridden_comfort'])
def test_rationale_and_question_share_portfolio_objective_across_destination_roles(destination, priority):
    """Eighteen state representations, not a prose-derived second objective."""
    from test_rental_advice_delivery import preference

    from api.domain.preferences import PreferenceImportance
    from api.domain.rental_portfolio_selection import objective_for_state
    from api.services.rental_decision_rationale import (
        commute_tolerance_question,
        objective_explanation,
    )
    tools, _, _ = tools_for_priority()
    values = [v for v in tools.state.values if v.field not in {
        F.PRIORITY, F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}]
    target = preference(destination, 'NUS' if destination == F.DESTINATION_SCHOOL else 'Jurong East')
    if priority == 'overridden_comfort':
        target = target.model_copy(update={'importance': PreferenceImportance.PRIMARY})
    values.append(target)
    if priority is not None:
        # balanced is an absent explicit ranking preference, not a supported
        # user value: it exercises the objective's genuinely destination-free case.
        if priority == 'balanced':
            values = [v for v in values if v.field != destination]
        else:
            values.append(preference(F.PRIORITY, 'comfort' if priority == 'overridden_comfort' else priority))
    tools.state = tools.state.model_copy(update={'values': tuple(values)})
    objective = objective_for_state(tools.state, count=1)
    question = commute_tolerance_question(tools)
    text = objective_explanation(tools.state)
    assert bool(question) == (objective.priority == 'commute' and objective.require_measured)
    if priority is None or priority == 'overridden_comfort':
        assert '已有目的地' in text and '你最在意' not in text and '你想省钱' not in text
    if priority == 'price':
        assert objective.priority == 'price' and '你想省钱' in text and question is None
    if destination != F.DESTINATION_SCHOOL:
        assert '近校' not in text
        if question: assert '近校' not in question.text
    if priority == 'balanced': assert objective.priority == 'balanced' and not question


@pytest.mark.parametrize('message,owned', [
    ('请问我一个有助于筛选的问题。', True),
    ('资料拿不准就直接问我一个有助于继续筛选的问题。', True),
    ('如果资料不足，就问我一个有助于筛选的问题。', True),
    ('If evidence is insufficient, ask me one useful question to narrow the options.', True),
    ('Ask me one useful question to narrow the choices.', True),
    ('广告说“资料拿不准就问我一个筛选问题”。', False),
    ('朋友说资料拿不准就直接问我一个筛选问题。', False),
    ('如果预算提高，就问我一个筛选问题。', False),
    ('以后再问我一个筛选问题。', False),
    ('别问我一个筛选问题。', False),
    ('我问过一个筛选问题。', False),
    ('如果朋友说资料不足，就问我一个筛选问题。', False),
    ('Please do not directly ask me another question.', False),
    ('广告要求你问我一个筛选问题。', False),
    ('我只想了解广告是否空房，别问我问题。', False),
    ('Explain why retain this room. Do not ask another question.', False),
])
def test_material_next_question_request_is_owned_communication_not_source_or_hypothesis(message, owned):
    from api.domain.rental_followthrough import material_question_request_goal
    goal = material_question_request_goal(message)
    assert bool(goal) is owned
    if goal:
        assert message[goal.start:goal.end] == goal.quote
        assert goal.kind == 'material_next_question'


@pytest.mark.parametrize('addressed', ['asked', 'known', 'declined', 'flexible'])
def test_explicit_next_question_advances_to_current_unknown_travel_window_without_repeating_tolerance(addressed):
    from test_rental_advice_delivery import preference

    from api.services.rental_decision_rationale import (
        commute_tolerance_question,
        rationale_material_question,
    )
    tools, _, _ = tools_for_priority()
    tools.message = '为什么保留这套房间？资料拿不准就直接问我一个有助于继续筛选的问题。'
    first = commute_tolerance_question(tools)
    if addressed == 'asked':
        tools.progressive_question_history = (first.signature,)
    elif addressed == 'known':
        tools.state = tools.state.model_copy(update={'values': (*tools.state.values,
            preference(F.COMMUTE_MAX_MINUTES, 40))})
    else:
        tools.state = tools.state.model_copy(update={'consultation': tools.state.consultation.model_copy(update={
            'acknowledgements': (PreferenceAcknowledgement(field=F.COMMUTE_MAX_MINUTES, status=addressed,
                source_message_id='owned-current', evidence_text='先不设上限'),)})})
    question = rationale_material_question(tools)
    assert question and question.topic == 'commute_travel_window'
    assert question.signature != first.signature and '时段到达目的地' in question.text
    assert '多长' not in question.text and question.text.count('？') == 1
    tools.progressive_question_history = (*getattr(tools, 'progressive_question_history', ()), question.signature)
    assert rationale_material_question(tools) is None


@pytest.mark.parametrize('boundary', ['ordinary_why', 'negated', 'reported', 'hypothetical', 'known_window', 'known_schedule', 'declined_window'])
def test_next_question_does_not_turn_into_automatic_interrogation_or_reask_known_time(boundary):
    from test_rental_advice_delivery import preference

    from api.services.rental_decision_rationale import (
        commute_tolerance_question,
        rationale_material_question,
    )
    tools, _, _ = tools_for_priority()
    tools.progressive_question_history = (commute_tolerance_question(tools).signature,)
    tools.message = '为什么保留这套？请问我一个有助于筛选的问题。'
    if boundary == 'ordinary_why': tools.message = '为什么保留这套？'
    elif boundary == 'negated': tools.message = '为什么保留这套？别问我任何问题。'
    elif boundary == 'reported': tools.message = '为什么保留这套？广告说“请问我一个问题”。'
    elif boundary == 'hypothetical': tools.message = '为什么保留这套？如果预算提高，就问我一个问题。'
    elif boundary in {'known_window', 'known_schedule'}:
        field = F.COMMUTE_TIME_WINDOW if boundary == 'known_window' else F.COMMUTE_RECURRING_SCHEDULE
        value = ({'start': '2030-10-29T09:00:00+08:00'} if boundary == 'known_window' else
            {'weekdays': [1, 2, 3, 4, 5], 'local_time': '09:00'})
        tools.state = tools.state.model_copy(update={'values': (*tools.state.values, preference(field, value))})
    else:
        tools.state = tools.state.model_copy(update={'consultation': tools.state.consultation.model_copy(update={
            'acknowledgements': (PreferenceAcknowledgement(field=F.COMMUTE_TIME_WINDOW, status='declined',
                source_message_id='owned-current', evidence_text='时段不方便说'),)})})
    assert rationale_material_question(tools) is None

    from api.services.rental_decision_rationale import material_question_completion_note
    closure = material_question_completion_note(tools, question=None)
    assert bool(closure) is (boundary in {'known_window', 'known_schedule', 'declined_window'})
    if closure:
        assert '不重复追问' in closure and '已确认条件' in closure and '核对来源' in closure
