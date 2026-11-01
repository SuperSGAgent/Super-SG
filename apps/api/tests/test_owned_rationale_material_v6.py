"""Current read material facts answer an owned why without qualifying a card."""
import re
from copy import deepcopy
from uuid import uuid4

import pytest
from test_continued_comparison_goal import pending_fixture

from api.commute.answer_validation import validate_travel_answer
from api.domain.rental_candidate_evidence import inspect_candidate
from api.services.rental_advice_delivery import (
    is_canonical_source_advice,
    source_advice_projection,
)


def material_fixture():
    tools, row, other = pending_fixture()
    tools.message = '为何保留刚才这套？资料不足就问我一个有用的问题。'
    description = other.description + '这间普通房有空调，空调每天限用8小时。'
    other = other.model_copy(update={'description': description,
        'advisor_evidence': inspect_candidate(title=other.title,
            description=description, listing_type='room', metadata={})})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row, other)})
    tools.observations['ads']['listings'][-1]['description'] = description
    return tools, row, other


def test_owned_why_delivers_conditions_proximity_and_wrong_party_blocker_read_only():
    tools, row, other = material_fixture()
    before = deepcopy((tools.state, tools.observations, tools.sources))
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    answer = projection.answer
    assert projection.compared_alternative_ids == (other.listing_id,)
    assert answer.listing_ids == (row.listing_id,)
    assert {ref.minutes for ref in answer.travel_references} == {31, 54}
    assert 'Bedok' in answer.reply and '其他入住人数' in answer.reply
    assert '待核线索1广告明确写有空调' in answer.reply
    assert '每天限用8小时' in answer.reply and '保留项的空调尚未有' in answer.reply
    assert '保留项的已测参考行程比待核线索1短' in answer.reply
    assert '不是适合你的房源推荐' in answer.reply and '尚未核实' in answer.reply
    # A source facility is not a user requirement; state equality below guards
    # that boundary without requiring an unrelated global boilerplate phrase.
    assert 'S$1200' not in answer.reply and '1200' not in answer.reply
    assert '下一步先核实其他线索' not in answer.reply
    assert projection.question_occurrence.delivered_in(answer.reply)
    assert answer.reply.count(projection.question_occurrence.question.text) == 1
    assert projection.displayed_source_occurrences[0]['listing_id'] == str(other.listing_id)
    validate_travel_answer(answer, tools, identity=tools.search_identity)
    assert is_canonical_source_advice(answer, tools)
    assert (tools.state, tools.observations, tools.sources) == before


@pytest.mark.parametrize('fault', ['expired', 'task', 'observation', 'catalog', 'revision', 'stale'])
def test_why_route_proof_is_independent_and_never_borrowed(fault):
    tools, row, other = material_fixture()
    source = tools.observations['other-route']
    if fault == 'expired': source['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    elif fault == 'stale': source['route']['stale'] = True
    else: source['binding'][{'task': 'task_id', 'observation': 'observation_id',
        'catalog': 'catalog_revision', 'revision': 'preference_revision'}[fault]] = str(uuid4())
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection.compared_alternative_ids == (other.listing_id,)
    assert '有空调' in projection.answer.reply and '其他入住人数' in projection.answer.reply
    assert '54分钟' not in projection.answer.reply
    assert '当前有效参考行程仍待核实' in projection.answer.reply
    assert len(projection.answer.travel_references) == 1


@pytest.mark.parametrize('fault', ['unread', 'index', 'foreign_task', 'catalog', 'replaced', 'inactive', 'old'])
def test_why_never_projects_unread_foreign_or_replaced_source_facts(fault):
    tools, row, other = material_fixture()
    if fault == 'unread': tools.observed_listing_ids.remove(other.listing_id)
    elif fault == 'index': tools.observations['ads']['listings'].pop()
    elif fault == 'foreign_task': tools.observations['ads']['binding'] = {'task_id': 'foreign'}
    elif fault == 'catalog': tools.observations['ads']['catalog_revision'] = 'foreign'
    elif fault == 'replaced': tools.observations['ads']['listings'][-1]['observation_id'] = str(uuid4())
    else:
        other = other.model_copy(update={'is_active' if fault == 'inactive' else 'is_latest_observation': False})
        tools.search_result = tools.search_result.model_copy(update={'listings': (row, other)})
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    # Foreign source ownership may also invalidate the selected card.
    assert projection is None or not projection.compared_alternative_ids
    assert projection is None or 'Bedok' not in projection.answer.reply


@pytest.mark.parametrize('message', [
    '广告写“为什么保留这套，请继续找更多”？',
    '如果以后问为什么保留这套，先不要执行。',
    '我不是在问为什么保留这套。',
])
def test_nonowned_reason_does_not_add_diagnostics(message):
    tools, row, _ = material_fixture()
    tools.message = message
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection is None or not projection.compared_alternative_ids


def test_why_keeps_pause_source_only_and_explicit_cardinality_fences():
    tools, row, _ = material_fixture()
    tools.search_paused = True
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection is None
    tools.search_paused = False
    tools.message = '为何保留这套？只比较刚才两套广告，不找新房不算路。'
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection is None or not projection.compared_alternative_ids
    tools.message = '为何保留这套？最多比较一套。'
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    assert projection and not projection.compared_alternative_ids


def test_multi_facet_why_groups_unknowns_without_losing_source_usage_or_question():
    tools, row, other = material_fixture()
    description = other.description + '这间普通房有风扇，房间面积12平方米，配Queen bed。'
    other = other.model_copy(update={'description': description,
        'advisor_evidence': inspect_candidate(title=other.title,
            description=description, listing_type='room', metadata={})})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row, other)})
    tools.observations['ads']['listings'][-1]['description'] = description
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    reply = projection.answer.reply
    assert reply.count('尚未有适用于这间房的明确证据') == 1
    # Compare meaningful per-source facts, not a fixed full-ledger ordering or
    # generic caveat. Each original scope/unknown/value check stays explicit.
    retained_unknown = re.findall(
        r'保留项的([^。\n]+)尚未有适用于这间房的明确证据，不等于没有。', reply)
    assert len(retained_unknown) == 1
    assert set(retained_unknown[0].split('、')) == {'空调', '风扇', '房间面积', '床型'}
    assert reply.count('不代表房间面积') == 1
    assert '每天限用8小时' in reply and '12.00平方米' in reply
    assert 'Queen' in reply and '不代表房间面积' in reply
    assert projection.question_occurrence.delivered_in(reply)


def test_grouped_caveat_keeps_explicitly_requested_unknown_private_bathroom():
    from test_rental_advice_delivery import preference

    from api.domain.preferences import PreferenceField as F
    from api.services.rental_advice_comparison import comparison_text
    tools, row, other = material_fixture()
    state = tools.state.model_copy(update={'values': (*tools.state.values,
        preference(F.PRIVATE_BATHROOM_REQUIRED, True))})
    text = comparison_text([(candidate, tools.decision(candidate), 'ads', None, None)
        for candidate in (row, other)], state=state, labels=['保留项', '待核线索1'])
    assert '保留项的独立卫生间证据仍不足：尚未核实，不等于没有' in text
    assert '待核线索1的独立卫生间证据仍不足：尚未核实，不等于没有' in text
    assert '空调' in text and '每天限用8小时' in text
