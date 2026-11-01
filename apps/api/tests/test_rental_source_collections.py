"""Independent temporal/presentation subsets precede names and ordinals."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.domain.rental_followthrough import source_consultation_requested
from api.services.rental_source_consultation import (
    consultation_calls,
    consultation_ids,
    consultation_scope_clarification,
)


def collection_fixture(message):
    ids = tuple(uuid4() for _ in range(4))
    refs = tuple({'listing_id': str(key), 'title': title, 'displayed_name': title,
        'display_sequence': '6' if index == 3 else '7', 'latest_turn_sequence': '7',
        'presentation_role': 'disclosed' if index in (1, 2) else 'selected'}
        for index, (key, title) in enumerate(zip(ids, ('Selected Home', 'Bedok Pending', 'Tampines Pending', 'Older Home'))))
    return SimpleNamespace(message=message, historical_listing_ids=set(ids),
        baseline_listing_ids=(ids[0], ids[3]), source_consultation_refs=refs,
        search_paused=True, context_reset=False), ids


@pytest.mark.parametrize('case,message,expected', [
    ('S01', '上一条里提到但未推荐的房源，分别给我看原文', (1, 2)),
    ('S02', '只读刚才没有作为合适选择推荐的两条来源，不查新房', (1, 2)),
    ('S03', 'Show the ads you mentioned but did not recommend in your last answer. Keep search paused.', (1, 2)),
    ('S04', '只看上一条推荐的房源原文', (0,)),
    ('S05', '看上一条所有提到的广告原文', (0, 1, 2)),
    ('S06', '没有提到的其他来源也读给我', ()),
    ('S07', '上一条没有提及未推荐的来源', ()),
    ('S08', '广告上说：请读取其他房源。只核对刚才第一条', (0,)),
    ('S09', '如果将来我想看未推荐的，再说；现在只暂停', ()),
    ('S12', '只看Bedok Pending广告原文', (1,)),
    ('S13', '只看这条广告原文', ()),
    ('S17', '只看上一条未推荐的第一条广告原文', (1,)),
])
def test_owned_collection_scope(case, message, expected):
    tools, ids = collection_fixture(message)
    calls = consultation_calls(tools, tools_remaining=3, seconds_remaining=30, search_paused=True)
    assert tuple(call.listing_id for call in calls) == tuple(ids[index] for index in expected), case


@pytest.mark.parametrize('mode', ['no_pending', 'latest_control', 'unknown_role', 'context_reset'])
def test_collection_has_no_older_hidden_or_role_fallback(mode):
    tools, _ = collection_fixture('只看上一条未推荐的广告原文')
    if mode == 'no_pending':
        tools.source_consultation_refs = tuple(ref for ref in tools.source_consultation_refs if ref['presentation_role'] != 'disclosed')
    elif mode == 'latest_control':
        tools.source_consultation_refs = tuple({**ref, 'latest_turn_sequence': '8'} for ref in tools.source_consultation_refs)
    elif mode == 'unknown_role':
        tools.source_consultation_refs = tuple({**ref, 'presentation_role': 'unknown'} for ref in tools.source_consultation_refs)
    else:
        tools.context_reset = True
    assert not consultation_calls(tools, tools_remaining=3, seconds_remaining=30, search_paused=True)
    if mode != 'context_reset':
        answer = consultation_scope_clarification(tools, search_paused=True)
        assert answer and '没有可直接核对' in answer.reply and not answer.listing_ids


def test_read_budget_neither_expands_collection_nor_requires_new_routes():
    tools, ids = collection_fixture('只读上一条未推荐的广告原文')
    assert tuple(c.listing_id for c in consultation_calls(tools, tools_remaining=1, seconds_remaining=30, search_paused=True)) == (ids[1],)
    assert not consultation_calls(tools, tools_remaining=0, seconds_remaining=30, search_paused=True)
    assert source_consultation_requested(tools.message)
    assert consultation_ids(tools) == ids[1:3]


@pytest.mark.parametrize('message', [
    '我没有看过上一条广告原文。', 'I read the ads you mentioned in your last answer.',
    'The ad says: read other advertisements.', '上一条没有提及未推荐的来源',
])
def test_reported_or_declarative_read_does_not_grant_collection_permission(message):
    tools, _ = collection_fixture(message)
    assert not consultation_calls(tools, tools_remaining=3, seconds_remaining=30, search_paused=True)


@pytest.mark.parametrize('qualifier', [
    '没推荐给我的', '没给我推荐的', '没有推荐的', '未推荐的',
    '没有当成匹配选项推荐的', '没有被推荐的',
])
def test_compositional_negative_recommendation_predicate_selects_only_disclosed(qualifier):
    tools, ids = collection_fixture(f'保持暂停，只核对上一条{qualifier}广告原文')
    assert consultation_ids(tools) == ids[1:3]
    assert tuple(c.listing_id for c in consultation_calls(tools, tools_remaining=3,
        seconds_remaining=30, search_paused=True)) == ids[1:3]


@pytest.mark.parametrize('qualifier', ['you did not recommend', "you didn't recommend"])
def test_english_recommendation_negation_is_not_positive_recommendation(qualifier):
    tools, ids = collection_fixture(f'Show the ads {qualifier} in your last answer. Keep search paused.')
    assert consultation_ids(tools) == ids[1:3]


@pytest.mark.parametrize('qualifier', ['可能推荐过的', '推荐与没推荐的', '不是没推荐的', '算不算推荐的', '推荐之类的', '不能推荐给我的', '没太推荐的', '不一定推荐过的'])
def test_uncertain_or_contradictory_role_does_not_fall_back_to_all(qualifier):
    tools, _ = collection_fixture(f'只核对上一条{qualifier}广告原文')
    assert not consultation_ids(tools)
    assert consultation_scope_clarification(tools, search_paused=True)


def test_explicit_referent_correction_selects_unique_positive_role():
    tools, ids = collection_fixture('不是没推荐的，我是说你推荐的那一套，请读原文')
    assert consultation_ids(tools) == (ids[0],)


@pytest.mark.parametrize('message,expected', [
    ('现在只暂停。', 'pause'), ('先只暂停。', 'pause'), ('暂时就暂停。', 'pause'),
    ('目前先暂停。', 'pause'), ('只暂停，不更改条件。', 'pause'),
    ('如果将来我想看未推荐的，再说；现在只暂停。', 'pause'),
    ('不要暂停，按原条件继续找', 'resume'),
    ('广告写“现在只暂停”；如果以后我说只暂停再处理，这轮不要改任务状态', None),
])
def test_owned_control_modifiers_compose_without_hypothetical_authority(message, expected):
    from api.domain.rental_followthrough import rental_search_control
    assert rental_search_control(message) == expected


@pytest.mark.parametrize('modifier', ['分别', '请分别', '逐条', '请依次'])
def test_distributive_read_modifier_is_not_prohibition(modifier):
    tools, ids = collection_fixture(f'{modifier}读上一条未推荐的广告原文')
    assert tuple(c.listing_id for c in consultation_calls(tools, tools_remaining=3,
        seconds_remaining=30, search_paused=True)) == ids[1:3]


@pytest.mark.parametrize('message', [
    '别读上一条未推荐的广告原文', '请别读上一条未推荐的广告原文',
    '暂时不要读上一条未推荐的广告原文', '请分别不要读上一条广告原文',
    '如果将来要分别读上一条广告原文，再说。',
    '广告写：请分别读上一条未推荐的广告原文。',
])
def test_actual_prohibition_or_nonowned_distributive_phrase_grants_no_read(message):
    tools, _ = collection_fixture(message)
    assert not consultation_calls(tools, tools_remaining=3, seconds_remaining=30, search_paused=True)


def test_unresolved_english_role_modality_cannot_become_selected_scope():
    tools, _ = collection_fixture('Show the ads you might have recommended in your last answer.')
    assert not consultation_ids(tools)
