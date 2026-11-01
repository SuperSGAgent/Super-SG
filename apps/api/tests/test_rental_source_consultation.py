from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_rental_price_validation import fixture

from api.domain.conversation_agent import AgentStep, FinalAnswer, ReadHome
from api.domain.rental_followthrough import source_consultation_requested
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_source_consultation import (
    consultation_calls,
    consultation_ids,
    consultation_scope_clarification,
    is_canonical_source_consultation,
    source_consultation_quote,
)


def source_fixture():
    tools, rows = fixture([('Alpha House', '小房600/月，普通房单人900。'),
        ('Beta House', '夫妻1200/月，水电网另摊。'), ('Gamma House', '单人1300/月包水电网。')])
    tools.message = '暂停，核对已展示广告：哪些是明确双人总月租，哪些水电另计？'
    tools.task_id = uuid4()
    tools.search_paused = True
    tools.search_is_partial = True
    tools.search_result.projection = SimpleNamespace(catalog_revision='current')
    tools.historical_listing_ids = {row.listing_id for row in rows}
    tools.baseline_listing_ids = tuple(row.listing_id for row in rows)
    tools.source_consultation_refs = tuple({'listing_id': str(row.listing_id), 'title': row.title} for row in rows)
    tools.sources, tools.source_listing_ids, tools.observations = {}, {}, {}
    return tools, rows


def add_read(tools, row, *, status='succeeded', catalog='current', task=None):
    handle = 'detail-' + str(row.listing_id)
    tools.sources[handle] = {'tool': 'listings.detail'}
    tools.source_listing_ids[handle] = {row.listing_id}
    tools.observations[handle] = {'tool': 'listings.detail', 'status': status,
        'catalog_revision': catalog, 'binding': {'task_id': str(task or tools.task_id)},
        'listing': {'listing_id': str(row.listing_id), 'observation_id': str(row.observation_id)}}


def test_exact_final8_request_authorizes_three_owned_reads_and_never_repeats_attempted():
    tools, rows = source_fixture()
    assert source_consultation_requested(tools.message)
    calls = consultation_calls(tools, tools_remaining=4, seconds_remaining=30, search_paused=True)
    assert tuple(call.listing_id for call in calls) == tools.baseline_listing_ids
    assert all(isinstance(call, ReadHome) for call in calls)
    assert not consultation_calls(tools, attempted_ids=tools.baseline_listing_ids,
        tools_remaining=4, seconds_remaining=30, search_paused=True)
    assert len(consultation_calls(tools, attempted_ids=(rows[0].listing_id,),
        tools_remaining=1, seconds_remaining=30, search_paused=True)) == 1


@pytest.mark.parametrize('remaining,seconds,paused', [(0,30,True),(4,.1,True),(4,30,False)])
def test_budget_deadline_and_pause_scope_bound_reads(remaining, seconds, paused):
    tools, _ = source_fixture()
    assert not consultation_calls(tools, tools_remaining=remaining, seconds_remaining=seconds, search_paused=paused)


@pytest.mark.parametrize('message', ['暂停，不要核对已展示广告', '假设核对已展示广告',
    '“核对已展示广告”是什么意思', '有人说核对已展示广告', '无需查看上面广告',
    '暂停。『核对已展示广告』', "暂停。'核对已展示广告'",
    '请继续找房，不用核对广告原文'])
def test_no_consent_or_hypothetical_quote_does_not_authorize_reads(message):
    tools, _ = source_fixture(); tools.message = message
    assert not consultation_calls(tools, tools_remaining=4, seconds_remaining=30, search_paused=True)


@pytest.mark.parametrize('message', ['暂停，核对已显示广告', '暂停，核对已列出的房源',
    '暂停，查看上面广告', '暂停，核对前面的广告'])
def test_display_reference_wording_has_same_owned_source_semantics(message):
    tools, _ = source_fixture(); tools.message = message
    assert len(consultation_calls(tools, tools_remaining=4, seconds_remaining=30, search_paused=True)) == 3


def test_explicit_single_ordinal_or_named_entity_does_not_read_other_ads():
    tools, rows = source_fixture()
    tools.message = '暂停，只核对已展示广告中的第一套广告原文'
    assert consultation_ids(tools) == (rows[0].listing_id,)
    tools.message = '暂停，只核对Beta House广告原文'
    assert consultation_ids(tools) == (rows[1].listing_id,)
    for message in ['暂停，核对这一个广告原文', '暂停，只核对Unseen House广告原文']:
        tools.message = message
        assert not consultation_ids(tools)
        clarification = consultation_scope_clarification(tools, search_paused=True)
        assert clarification is not None and clarification.intent == 'ask'
        assert not clarification.listing_ids and not clarification.citations


@pytest.mark.parametrize('ordinal', ['四', '4', '零', '0', '十', '10', '一百', '100', '几', '-1'])
def test_unbound_or_unsupported_ordinal_clarifies_without_expanding_sources(ordinal):
    tools, _ = source_fixture()
    tools.message = f'暂停，只核对第{ordinal}套原文。'
    assert source_consultation_requested(tools.message)
    assert not consultation_ids(tools)
    assert not consultation_calls(tools, tools_remaining=4, seconds_remaining=30, search_paused=True)
    assert consultation_scope_clarification(tools, search_paused=True) is not None


@pytest.mark.parametrize('ordinal', ['四', '4'])
def test_valid_fourth_owned_ordinal_reads_only_that_source(ordinal):
    tools, _ = source_fixture()
    fourth = uuid4()
    tools.historical_listing_ids.add(fourth)
    tools.baseline_listing_ids += (fourth,)
    tools.message = f'暂停，只核对第{ordinal}套原文。'
    assert consultation_ids(tools) == (fourth,)
    assert tuple(call.listing_id for call in consultation_calls(tools,
        tools_remaining=4, seconds_remaining=30, search_paused=True)) == (fourth,)


def test_more_than_three_explicit_sources_requires_scope_clarification():
    tools, _ = source_fixture()
    fourth = uuid4()
    tools.historical_listing_ids.add(fourth)
    tools.baseline_listing_ids += (fourth,)
    tools.message = '暂停，核对第一套、第二套、第三套、第四套原文。'
    assert not consultation_ids(tools)
    assert consultation_scope_clarification(tools, search_paused=True) is not None


@pytest.mark.parametrize('excluded', ['不要读取第三套广告。', '假设核对第三套广告。',
    '『核对第三套广告原文』', "'核对第三套广告原文'", '不看第三套广告。'])
def test_denied_or_quoted_or_hypothetical_ordinal_cannot_expand_first_source(excluded):
    tools, rows = source_fixture()
    tools.message = '暂停。只核对第一套广告原文。' + excluded
    assert source_consultation_requested(tools.message)
    assert consultation_ids(tools) == (rows[0].listing_id,)


def test_no_history_means_no_read_not_unrelated_search():
    tools, _ = source_fixture(); tools.historical_listing_ids.clear()
    assert not consultation_calls(tools, tools_remaining=4, seconds_remaining=30, search_paused=True)
    assert source_consultation_quote(tools) is None


def test_unread_history_cannot_be_quoted_but_actual_details_bind_validate_without_new_calls():
    tools, rows = source_fixture()
    assert source_consultation_quote(tools) is None
    for row in rows: add_read(tools, row)
    quote = source_consultation_quote(tools)
    validate_answer(bind_execution_evidence(quote, tools, search_paused=True), tools)
    assert quote.listing_ids == tools.baseline_listing_ids
    assert '普通房单人900' in quote.reply and '900/月' not in quote.reply
    assert is_canonical_source_consultation(FinalAnswer.model_validate(quote.model_dump(exclude={'action','calls'})), tools)
    with pytest.raises(ValueError, match='SOURCE_CONSULTATION_NOT_DELIVERED'):
        validate_answer(AgentStep(action='answer', reply='无法读取已展示广告原文。'), tools)


@pytest.mark.parametrize('fault', ['failed', 'catalog', 'foreign_task', 'foreign_id', 'old_observation', 'stale_state'])
def test_failed_or_foreign_details_never_authorize_canonical_source_quote(fault):
    tools, rows = source_fixture(); add_read(tools, rows[0])
    handle = next(iter(tools.observations)); source = tools.observations[handle]
    if fault == 'failed': source['status'] = 'failed'
    elif fault == 'catalog': source['catalog_revision'] = 'old'
    elif fault == 'foreign_task': source['binding']['task_id'] = str(uuid4())
    elif fault == 'foreign_id': tools.historical_listing_ids.remove(rows[0].listing_id)
    elif fault == 'old_observation': source['listing']['observation_id'] = str(uuid4())
    else: tools.search_identity = 'old'
    assert source_consultation_quote(tools) is None


def test_partial_reads_stay_partial_and_edited_rawprice_is_not_canonical():
    tools, rows = source_fixture(); add_read(tools, rows[0])
    quote = source_consultation_quote(tools)
    assert '另有2条' in quote.reply
    changed = quote.model_copy(update={'reply': quote.reply.replace('单人900。','单人900/月。')})
    assert not is_canonical_source_consultation(changed, tools)
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_answer(bind_execution_evidence(changed, tools, search_paused=True), tools)
