"""A source-presentation clock is distinct from the literal latest-reply clock."""
import pytest
from test_composite_source_frame_selection import bound_case

from api.services.rental_task_lifecycle import reconcile_goal_scope


@pytest.mark.parametrize('prefix', ['', '第三条太贵。', '不要看第三条广告。'])
@pytest.mark.parametrize('selector', ['第一条 Second House', '第一条 First House和Second House'])
def test_independent_selector_cannot_hide_a_conflicting_name_behind_ordinal(prefix, selector):
    tools, _, purpose = bound_case(f'请核对{selector}广告是什么房型？', prefix=prefix)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('prefix', ['', '第三条太贵。'])
@pytest.mark.parametrize('selector,picked', [('第一条 First House', 0), ('第二条 Second House', 1)])
def test_independent_matching_ordinal_and_name_still_bind(prefix, selector, picked):
    tools, ids, purpose = bound_case(f'请核对{selector}广告是什么房型？', prefix=prefix, picked=picked)
    _, scope = reconcile_goal_scope(tools, purpose)
    assert scope == {str(ids[picked])}


@pytest.mark.parametrize('prefix', ['', '第三条太贵。'])
@pytest.mark.parametrize('other_name,accepted', [('Second House', True), ('Pending House', False)])
def test_plural_ordinals_and_names_preserve_scope_without_ignoring_conflicts(prefix, other_name, accepted):
    tools, ids, purpose = bound_case(
        f'请核对第一条First House和第二条{other_name}广告是什么房型？', prefix=prefix)
    purpose = purpose.model_copy(update={'goals': (purpose.goals[0].model_copy(
        update={'listing_ids': tuple(map(str, ids[:2]))}),)})
    if accepted:
        _, scope = reconcile_goal_scope(tools, purpose)
        assert scope == set(map(str, ids[:2]))
    else:
        with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
            reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('carrier', [
    '第一条 Second House', 'First House和Second House第一条',
])
@pytest.mark.parametrize('embedded', [True, False])
def test_complete_singular_carrier_rejects_other_known_source_names(carrier, embedded):
    lead = f'只核对上一份结果里的{carrier}广告：'
    tools, _, purpose = bound_case(lead + '它是什么房型？' if embedded else '它是什么房型？',
        prefix='' if embedded else lead)
    before = purpose.model_dump()
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)
    assert purpose.model_dump() == before and not tools.task_state.nodes


@pytest.mark.parametrize('embedded', [True, False])
def test_matching_name_in_complete_singular_carrier_preserves_first(embedded):
    lead = '只核对上一份结果里的第一条 First House 广告：'
    tools, ids, purpose = bound_case(lead + '它是什么房型？' if embedded else '它是什么房型？',
        prefix='' if embedded else lead)
    _, scope = reconcile_goal_scope(tools, purpose)
    assert scope == {str(ids[0])} and not tools.task_state.nodes


@pytest.mark.parametrize('ordinal,picked', [('第一', 0), ('第二', 1)])
def test_previous_result_source_ordinal_survives_source_free_reply(ordinal, picked):
    tools, ids, purpose = bound_case(f'只核对上一份结果里的{ordinal}条广告：它是什么房型？',
        prefix='', picked=picked)
    tools.source_consultation_refs = tuple({**ref, 'display_sequence': '1',
        'latest_turn_sequence': '2'} for ref in tools.source_consultation_refs)
    before = purpose.model_dump()
    accepted, scope = reconcile_goal_scope(tools, purpose)
    assert scope == {str(ids[picked])}
    assert accepted.goals[0].listing_ids == (str(ids[picked]),)
    assert purpose.model_dump() == before and tools.task_state.search_paused
    assert not tools.task_state.nodes


@pytest.mark.parametrize('quote', ['只核对上一条回复里第一条广告：它是什么房型？',
    '只核对上一条未推荐的第一条广告：它是什么房型？'])
def test_literal_latest_source_free_answer_never_borrows_an_older_result(quote):
    tools, _, purpose = bound_case(quote, prefix='')
    tools.source_consultation_refs = tuple({**ref, 'display_sequence': '1',
        'latest_turn_sequence': '2'} for ref in tools.source_consultation_refs)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('picked', [1, 2])
def test_retained_presentation_cannot_repair_a_wrong_nonempty_id(picked):
    tools, _, purpose = bound_case('只核对上一份结果里的第一条广告：它是什么房型？',
        prefix='', picked=picked)
    tools.source_consultation_refs = tuple({**ref, 'display_sequence': '1',
        'latest_turn_sequence': '2'} for ref in tools.source_consultation_refs)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('picked,accepted', [(2, True), (1, False)])
def test_ordinal_uses_one_newest_presentation_not_union_of_older_groups(picked, accepted):
    tools, ids, purpose = bound_case('只核对上一份结果里的第二条广告：它是什么房型？',
        prefix='', picked=picked)
    tools.source_consultation_refs = tuple({**ref,
        'display_sequence': '1' if i == 1 else '2', 'latest_turn_sequence': '3'}
        for i, ref in enumerate(tools.source_consultation_refs))
    if accepted:
        _, scope = reconcile_goal_scope(tools, purpose)
        assert scope == {str(ids[2])}
    else:
        with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
            reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('field,value', [('display_sequence', None),
    ('display_sequence', 'future'), ('display_sequence', '3'),
    ('display_sequence', '-1'), ('display_sequence', '01'),
    ('latest_turn_sequence', '02')])
def test_unknown_or_future_presentation_metadata_cannot_grant_source_scope(field, value):
    tools, _, purpose = bound_case('只核对上一份结果里的第一条广告：它是什么房型？', prefix='')
    tools.source_consultation_refs = tuple({**ref, 'display_sequence': '1',
        'latest_turn_sequence': '2', field: value} for ref in tools.source_consultation_refs)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('question', ['第二条广告是什么房型？',
    'Second House 广告是什么房型？', 'First House 和 Second House 广告是什么房型？',
    '第一条 Second House 广告是什么房型？'])
def test_embedded_first_carrier_cannot_mask_conflicting_question_selector(question):
    quote = '只核对上一份结果里的第一条广告：' + question
    tools, _, purpose = bound_case(quote, prefix='')
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('other_title,accepted', [('First House', False), ('House', True)])
def test_carrier_uses_shared_name_ambiguity_and_longest_alias_rules(other_title, accepted):
    quote = '只核对上一份结果里的第一条 First House 广告：它是什么房型？'
    tools, ids, purpose = bound_case(quote, prefix='')
    tools.source_consultation_refs = tuple({**ref, 'title': other_title} if i == 1 else ref
        for i, ref in enumerate(tools.source_consultation_refs))
    if accepted:
        _, scope = reconcile_goal_scope(tools, purpose)
        assert scope == {str(ids[0])}
    else:
        with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
            reconcile_goal_scope(tools, purpose)


def test_older_disclosed_name_can_reject_carrier_but_never_expand_current_group():
    quote = '只核对上一份结果里的第一条 Second House 广告：它是什么房型？'
    tools, _, purpose = bound_case(quote, prefix='')
    tools.source_consultation_refs = tuple({**ref,
        'display_sequence': '1' if i == 1 else '2', 'latest_turn_sequence': '3'}
        for i, ref in enumerate(tools.source_consultation_refs))
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, purpose)


@pytest.mark.parametrize('prefix', ['房东说：', '假如', '不要', '“'])
def test_embedded_carrier_keeps_full_original_noncurrent_provenance(prefix):
    quote = '只核对上一份结果里的第一条广告：它是什么房型？'
    with pytest.raises(ValueError):
        tools, _, purpose = bound_case(quote, prefix=prefix)
        reconcile_goal_scope(tools, purpose)
