"""SPEC065: current question priority and explicit bill indifference."""
import pytest
from test_consultation_strategy import inventory
from test_semantic_reconciliation import apply_text, operation

from api.domain.place_information import (
    place_information_answer,
    place_information_query,
)
from api.domain.preferences import PreferenceField as F
from api.enrichment.domain import AddressCandidate, AddressResolution
from api.services.rental_advisor import choose_decision
from api.services.rental_search import search_request_for_preferences


@pytest.mark.parametrize("text", ["水电网包或者不包都可以", "水电包不包都行", "水电含不含无所谓", "With or without utilities is fine", "utilities included or not, either is fine"])
def test_indifference_does_not_become_inclusion_filter(text):
    state, _ = apply_text(text, operations=(operation(F.UTILITIES_INCLUDED_REQUIRED, True, text),))
    values = {v.field: v.value for v in state.values}
    assert values.get(F.UTILITIES_INCLUDED_REQUIRED) is False
    assert not state.pending_clarifications
    assert not any(c.type == 'utilities_included' for c in search_request_for_preferences(state).criteria)


def test_truncated_positive_quote_cannot_override_full_clause():
    text = "预算不超过1500，水电网包或者不包都可以"
    state, _ = apply_text(text, operations=(operation(F.UTILITIES_INCLUDED_REQUIRED, True, '水电网包'),))
    assert not any(c.type == 'utilities_included' for c in search_request_for_preferences(state).criteria)
    assert next(v.value for v in state.values if v.field == F.BUDGET_MAX_MONTHLY_SGD) == 1500


def test_existing_inclusion_condition_can_be_relaxed_without_losing_budget():
    previous, _ = apply_text('预算不超过1500，必须包水电')
    state, _ = apply_text('水电网包或者不包都可以',previous)
    assert next(v.value for v in state.values if v.field == F.UTILITIES_INCLUDED_REQUIRED) is False
    assert any(c.criterion_id == 'preference:budget' for c in search_request_for_preferences(state).criteria)
    assert not any(c.type == 'utilities_included' for c in search_request_for_preferences(state).criteria)


@pytest.mark.parametrize('message', ['你知道SMU在哪里吗', 'SMU在哪儿？', 'Where is SMU?', '学校在哪里？'])
def test_school_question_is_an_information_request_not_a_slot(message):
    state, _ = apply_text('我在SMU上学，想租房间')
    assert place_information_query(state,message) == 'SMU'


def test_first_housing_intent_is_not_a_location_question():
    state, _ = apply_text('我在SMU上学')
    assert place_information_query(state,'想找靠近学校的房子') is None


def test_ambiguous_source_answers_without_selecting_a_route_or_unrelated_question():
    state, _ = apply_text('我在SMU上学')
    result = AddressResolution(query_text='SMU',precision='area',ambiguous=True,
        candidates=[AddressCandidate(address='40 STAMFORD ROAD SMU CONNEXION SINGAPORE 178908',latitude=1.29,longitude=103.84)])
    answer = place_information_answer('SMU',result,message='SMU在哪里？')
    decision = choose_decision(state,'SMU在哪里？',inventory(),place_answer=answer)
    assert decision.action == 'advise' and not decision.questions
    assert '40 STAMFORD ROAD' in decision.summary and 'OneMap' in decision.summary
    assert '不会擅自选定' in decision.summary and '月租金预算大约多少' not in decision.summary


def test_provider_failure_does_not_fabricate_address_or_continue_questionnaire():
    state, _ = apply_text('我在SMU上学')
    answer = place_information_answer('SMU',None,message='SMU在哪里？')
    decision = choose_decision(state,'SMU在哪里？',inventory(),place_answer=answer)
    assert decision.action == 'advise' and not decision.questions
    assert '未能核实' in decision.summary and 'STAMFORD' not in decision.summary


def test_self_occupied_bedroom_is_not_a_missing_privacy_question():
    state, _ = apply_text('我在SMU读研，想找自己住的房间，每个月最多1400。包不包水电都可以。')
    assert next(v.value for v in state.values if v.field == F.RENTAL_PRIVACY) == 'private_room'
    decision = choose_decision(state, '自己住的房间', inventory())
    assert not any(q.field == F.RENTAL_PRIVACY for q in decision.questions)


def test_pure_place_question_cannot_add_a_school_constraint():
    text = '你知道SMU在哪里吗'
    state, _ = apply_text(text, operations=(operation(F.DESTINATION_SCHOOL, 'SMU', 'SMU'),))
    assert not state.values and not state.pending_clarifications
    assert place_information_query(state,text) == 'SMU'


def test_near_school_does_not_dump_unlocated_price_matches():
    history = ({'role':'user','content':'我在SMU上学，想找一个靠近学校的房子'},)
    state, _ = apply_text('我在SMU上学，想租独立房间，预算不超过1500，水电包不包都可以')
    decision = choose_decision(state,'预算不超过1500，水电包不包都可以',inventory(),recent_messages=history)
    assert decision.action == 'ask' and len(decision.questions)==1
    assert decision.questions[0].field == F.COMMUTE_MAX_MINUTES
    assert not decision.candidate_ids
    assert '不用选择交通方式' in decision.summary
    second = choose_decision(state,'我没决定',inventory(),recent_messages=(*history,{'role':'assistant','content':decision.summary}))
    assert second.action == 'advise' and not second.questions and not second.candidate_ids
