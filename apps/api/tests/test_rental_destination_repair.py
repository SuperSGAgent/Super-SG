"""Endpoint failure must lead to a useful owned question, never fake matches."""
from types import SimpleNamespace

import pytest
from test_dynamic_places import point
from test_rental_advice_delivery import fixture, preference
from test_rental_task_lifecycle_v2 import tools_for

from api.domain.preferences import PreferenceField as F
from api.domain.rental_readiness import RentalDestinationClarification
from api.services.dynamic_places import DynamicPlaceLookup
from api.services.rental_active_goals import _current_answer_fields
from api.services.rental_completion import destination_clarification, finalize_task_turn


def unresolved(query='NUS', *, ambiguous=True):
    return {'tool': 'places.lookup', 'query': query, 'status': 'succeeded',
        'resolution_status': 'unresolved', 'resolution': {'ambiguous': ambiguous,
            'candidates': [{'address': '21 LOWER KENT RIDGE ROAD'}, {'address': '10 KENT RIDGE CRESCENT'}]}}


@pytest.mark.parametrize('ambiguous', [True, False])
def test_finalizer_renders_actual_destination_failure_and_keeps_question_proof(ambiguous):
    tools = tools_for()
    tools.state = tools.original = fixture()[0].state
    tools.observations = {'lookup': unresolved(ambiguous=ambiguous)}
    tools.task_state = tools.task_state.set_execution_blockers(('TASK.DESTINATION_UNRESOLVED',))
    answer, state, proof = finalize_task_turn(tools)
    assert answer.intent == 'ask' and not answer.listing_ids
    assert 'NUS' in answer.reply and '尚未搜索房源' in answer.reply
    assert ('多个地址' in answer.reply) is ambiguous
    assert '附近车站' in answer.reply
    requirement, text, start = tools._canonical_intake_delivery
    assert requirement.reason == ('ambiguous' if ambiguous else 'not_found')
    assert answer.reply[start:start + len(text)] == text
    assert proof['status'] == 'partial' and all(item.status == 'partial' for item in state.completion)


def test_provider_failure_does_not_fabricate_a_question_or_missing_budget():
    tools = tools_for()
    tools.state = tools.original = fixture()[0].state
    tools.observations = {'lookup': {'tool': 'places.lookup', 'query': 'NUS',
        'status': 'failed', 'code': 'TEST.DESTINATION_PROVIDER_UNAVAILABLE'}}
    tools.task_state = tools.task_state.set_execution_blockers(('TASK.DESTINATION_UNRESOLVED',))
    answer, _, proof = finalize_task_turn(tools)
    assert answer.intent == 'advise' and '地点解析的执行问题' in answer.reply
    assert '请补充' not in answer.reply and tools._canonical_intake_delivery is None
    assert proof['status'] == 'partial'


def test_multiple_destinations_require_an_explicit_scope_choice_not_silent_priority():
    tools = tools_for()
    tools.state = tools.original = fixture()[0].state
    tools.state = tools.state.model_copy(update={'values': (*tools.state.values,
        preference(F.DESTINATION_WORKPLACE, 'SMU'))})
    tools.original = tools.state
    tools.task_state = tools.task_state.set_execution_blockers(('TASK.DESTINATION_SCOPE_UNRESOLVED',))
    answer, _, _ = finalize_task_turn(tools)
    assert 'NUS' in answer.reply and 'SMU' in answer.reply and '保留哪个' in answer.reply
    assert tools._canonical_intake_delivery[0].reason == 'multiple'


@pytest.mark.parametrize('raw', ['NUS', 'SMU', 'NTU', 'SIM'])
def test_personal_destination_reuses_existing_reversible_campus_reference_only(raw):
    from api.domain.campus_references import campus_query
    calls = []
    reference = campus_query(raw)
    def resolve(query):
        calls.append(query)
        return point(reference)
    result = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), destination_reference=True).resolve(raw)
    assert result.query_text == raw and calls == [reference]
    calls.clear()
    DynamicPlaceLookup(SimpleNamespace(resolve=resolve)).resolve(raw)
    assert calls[0] != reference  # Generic facts may expand a name, not choose a campus building.


def test_refinement_cannot_be_activated_by_same_place_budget_edit_or_old_answer():
    from api.domain.rental_update_obligation import (
        CurrentUpdateObligation,
        UpdateTarget,
    )
    tools = tools_for()
    tools.state = tools.original = fixture()[0].state
    requirement = destination_clarification(tools.state, {'lookup': unresolved()})
    obligation = CurrentUpdateObligation(source_message_id=tools.message_id).model_copy(update={'accepted': (UpdateTarget(
        field='destination.school', action='set'),)})
    tools.task_state = tools.task_state.model_copy(update={'update_obligation': obligation})
    assert _current_answer_fields(tools, requirement) == ()
    refined = preference(F.DESTINATION_SCHOOL, 'NUS Kent Ridge').model_copy(update={'source_message_id': tools.message_id})
    tools.state = tools.state.model_copy(update={'values': tuple(
        refined if value.field == F.DESTINATION_SCHOOL else value for value in tools.state.values)})
    assert _current_answer_fields(tools, requirement) == ('destination.school',)
    stale = RentalDestinationClarification(reason='ambiguous', target_fields=(F.DESTINATION_SCHOOL,),
        destinations=((F.DESTINATION_SCHOOL, 'SMU'),))
    assert _current_answer_fields(tools, stale) == ()


def test_destination_reference_never_replaces_explicit_faculty_with_main_campus():
    from api.domain.campus_references import NUS_QUERY
    from api.enrichment.domain import AddressResolution
    calls = []
    def resolve(query):
        calls.append(query)
        return (point(NUS_QUERY) if query == NUS_QUERY else
            AddressResolution(query_text=query, precision='unresolved', ambiguous=False))
    result = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), destination_reference=True).resolve('NUS医学院')
    assert result.latitude is None and result.query_text == 'NUS医学院'
    assert calls[0] != NUS_QUERY


@pytest.mark.parametrize('blocker,field,value,expected', [
    ('TASK.ROUTE_CAPABILITY_NOT_ADMITTED', None, None, '维护人员'),
    ('TASK.ROUTE_SCENARIO_UNSUPPORTED', F.COMMUTE_MODE, 'drive', '公共交通或步行'),
    ('TASK.ROUTE_SCENARIO_UNSUPPORTED', F.COMMUTE_TIME_SEMANTICS, 'arrive_by', '到达时间'),
])
def test_known_route_blocker_reports_real_capability_gap_without_inventory_or_input_claim(blocker, field, value, expected):
    tools = tools_for()
    tools.state = fixture()[0].state
    if field is not None:
        tools.state = tools.state.model_copy(update={'values': (*tools.state.values, preference(field, value))})
    tools.original = tools.state
    before = tools.state.model_dump()
    tools.task_state = tools.task_state.set_execution_blockers((blocker,))
    answer, _, proof = finalize_task_turn(tools)
    assert expected in answer.reply and not answer.listing_ids
    assert '请补充地点' not in answer.reply
    assert '每月租金预算' not in answer.reply and tools._canonical_intake_delivery is None
    assert tools.state.model_dump() == before and proof['status'] == 'partial'
