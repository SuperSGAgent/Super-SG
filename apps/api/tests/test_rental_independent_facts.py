"""Positive registered identity/current lookup proofs, not free reviewer prose."""
from datetime import UTC, datetime, timedelta

import pytest

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState
from api.enrichment.domain import AddressResolution
from api.services.conversation_agent import validate_answer
from api.services.conversation_tools import ConversationTools
from api.services.rental_independent_facts import (
    independent_factual_answer,
    response_only_scope,
)


def tools(message):
    return ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='current')


@pytest.mark.parametrize('question, expected', [
    ('另问NUS是什么学校', '新加坡国立大学'),
    ('请问金文泰是什么地方？', 'clementi'),
    ('What is NUS?', 'national university of singapore'),
    ('请问“NUS”是什么学校？', '新加坡国立大学'),
])
def test_exact_registered_identity_is_answered_without_location_inference(question, expected):
    t = tools(question)
    answer = independent_factual_answer(t)
    assert expected in answer.reply
    validate_answer(answer, t)
    assert not answer.listing_ids and not answer.citations and not t.patch.operations


@pytest.mark.parametrize('question', [
    'NUS UTown是什么学校？', '假设NUS是什么学校？', '广告写：NUS是什么学校？',
    '“NUS是什么学校？”只是例子', 'NUS附近有多少便宜房间？',
])
def test_no_substring_alias_hypothetical_or_reported_request_projection(question):
    assert independent_factual_answer(tools(question)) is None


@pytest.mark.parametrize('message,only_response', [
    ('NUS是什么学校？', True),
    ('先暂停，NUS是什么学校？', True),
    ('只是了解NUS在哪里，不修改找房条件', True),
    ('实际一个人入住，另问NUS是什么学校', False),
    ('预算1500，请问NUS在哪里', False),
    ('需要做饭，先暂停，请问NUS在哪里', False),
])
def test_actual_communication_scope_not_tool_execution_proves_response_only(message, only_response):
    assert response_only_scope(tools(message)) is only_response


@pytest.mark.parametrize('fresh,ambiguous,query_matches,expected', [
    (True, False, True, '1 SYNTHETIC ROAD'),
    (False, False, True, '没有核实到'),
    (True, True, True, '没有核实到'),
    (True, False, False, '没有核实到'),
])
def test_only_current_trusted_exact_query_lookup_can_supply_address(fresh, ambiguous, query_matches, expected):
    t = tools('请问学校大楼在哪里？')
    resolution = AddressResolution(query_text='学校大楼' if query_matches else '别的学校',
        standardized_address='1 SYNTHETIC ROAD', precision='unresolved' if ambiguous else 'building',
        ambiguous=ambiguous, latitude=None if ambiguous else 1.3,
        longitude=None if ambiguous else 103.8, provider_version='common-elastic-v2')
    t.sources['current-source'] = {'tool': 'places.lookup'}
    t.observations['current-source'] = {'tool': 'places.lookup', 'status': 'succeeded', 'query': '学校大楼',
        'resolution': resolution.model_dump(mode='json'),
        'observed_at': (datetime.now(UTC) - timedelta(seconds=0 if fresh else 600)).isoformat()}
    answer = independent_factual_answer(t)
    assert expected in answer.reply
    validate_answer(answer, t)
    assert answer.citations == ('current-source',) and not answer.listing_ids
