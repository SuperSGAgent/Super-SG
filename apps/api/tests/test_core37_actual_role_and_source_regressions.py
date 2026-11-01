"""Development checks from CORE36 first results; not blind business acceptance."""
from copy import copy
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from test_rental_task_v2_source_browse_delivery import typed_browse

from api.domain.model_preferences import apply_model_preference_patch
from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.rental_followthrough import (
    affirmative_pause_clauses,
    rental_search_control,
)
from api.domain.renter_actor import bind_renter_actor_context
from api.services.rental_completion import finalize_task_turn

SISTER = ('我是男生，上夜班，不过这次房间是给妹妹找的。她是马来西亚女生，'
          '白班，一个人住，想自己一间普通房，房租连水电每月900以内，北部或东北部都可以。')
BROTHER = ('这事改了，是给弟弟住，不是妹妹。他也是马来西亚人，男生、白班、不抽烟，'
           '还是一个人一间，预算和地区先不变。')


@pytest.mark.parametrize('writer', ['model', 'strict'])
def test_current_room_beneficiary_owns_literal_party_budget_and_replacement(writer):
    identity = {'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'current'}
    actor = bind_renter_actor_context(reports=(SISTER,), current_message=SISTER, owned_context=identity)
    assert actor.actor_label == '妹妹'
    patch = PreferencePatch(base_revision=0, operations=[
        {'op': 'set', 'field': field, 'value': value, 'strength': 'hard',
         'source_message_id': 'current', 'evidence_text': quote}
        for field, value, quote in [
            ('household.occupants', 1, '一个人住'),
            ('budget.max_monthly_sgd', 900, '房租连水电每月900以内'),
        ]
    ])
    kw = {'client_message_id': 'current', 'user_message': SISTER, 'proposed_profile': None,
          'accepted_at': datetime(2026, 11, 1, tzinfo=UTC), 'actor_context': actor, 'owned_context': identity}
    state = (apply_model_preference_patch(PreferenceState(), patch, **kw) if writer == 'model'
             else apply_preference_patch(PreferenceState(), patch, strict_proposal=True, **kw)).state
    assert {v.field.value: v.value for v in state.values} == {
        'household.occupants': 1, 'budget.max_monthly_sgd': 900,
    }
    current = bind_renter_actor_context(reports=(SISTER, BROTHER), current_message=BROTHER, owned_context=identity)
    assert current.actor_label == '弟弟'


@pytest.mark.parametrize('message,paused', [
    ('先停下，不要继续搜或查路线，先把这次找房停住。', True),
    ('广告写“不要继续搜或查路线”。', False),
    ('如果我说不要继续搜或查路线，会怎样？', False),
    ('不要停止搜索。', False),
    ('不要继续搜身。', False),
    ('不要继续搜账号。', False),
])
def test_original_compound_restrictive_search_has_no_positive_permission(message, paused):
    assert bool(tuple(affirmative_pause_clauses(message))) is paused
    assert (rental_search_control(message) == 'pause') is paused


def test_source_example_canonical_title_is_not_a_different_generic_title_claim():
    tools, rows = typed_browse()
    selected, duplicate = copy(rows[0]), copy(rows[1])
    selected.title = 'Buangkok万国地铁站附近有普通房出租'
    duplicate.listing_id, duplicate.title = uuid4(), '普通房出租'
    tools.search_result.listings = (selected, rows[1], duplicate)
    tools.search_result.total = 3
    answer, _, proof = finalize_task_turn(tools)
    assert answer.listing_ids == (selected.listing_id, rows[1].listing_id)
    assert 'Buangkok万国地铁站附近有普通房出租' in answer.reply
    assert '尚未完成到目的地' not in answer.reply
    assert proof['status'] == 'delivered'


@pytest.mark.parametrize('message', [
    '广告写“这次房间是给妹妹找的”，她一个人住。',
    '如果这次房间是给妹妹找的，她一个人住，会怎样？',
    '这次房间是给妹妹还是弟弟找的。',
    '是给弟弟住，不是弟弟。',
    '是给弟弟住，不是我的实际情况。',
    '是给弟弟住，不是一个人住。',
    '是给弟弟住，不是一千。',
    '是给弟弟住，预算不是900。',
])
def test_beneficiary_never_strips_source_ambiguity_or_same_target_denial(message):
    from api.domain.renter_actor import DeclarationStatus, renter_declarations

    declarations = renter_declarations(message)
    if '预算不是900' in message:
        # The role can be actual while an independent negative budget remains
        # negative; its original source must never be rewritten by role proof.
        assert any(d.status == DeclarationStatus.AFFIRMED for d in declarations)
        patch = PreferencePatch(base_revision=0, operations=[{
            'op': 'set', 'field': 'budget.max_monthly_sgd', 'value': 900,
            'strength': 'hard', 'source_message_id': 'current', 'evidence_text': '900',
        }])
        with pytest.raises(ValueError):
            apply_model_preference_patch(PreferenceState(), patch, client_message_id='current',
                                         user_message=message, proposed_profile=None)
    else:
        assert not any(d.status == DeclarationStatus.AFFIRMED for d in declarations)


@pytest.mark.parametrize('writer', ['model', 'strict'])
def test_original_literal_amenities_framing_preserves_unknown_network_without_inventing_supply(writer):
    message = '我一个男生，想找北部一人住的普通房，月租加水电最多1000。能有空调和网络就好，先帮我找找。'
    patch = PreferencePatch(base_revision=0, operations=[{
        'op': 'set', 'field': 'amenities', 'value': '空调和网络', 'strength': 'hard',
        'source_message_id': 'current', 'evidence_text': '能有空调和网络就好',
    }])
    kw = {'client_message_id': 'current', 'user_message': message, 'proposed_profile': None}
    result = (apply_model_preference_patch(PreferenceState(), patch, **kw) if writer == 'model'
              else apply_preference_patch(PreferenceState(), patch, strict_proposal=True, **kw))
    value = result.state.values[0]
    assert value.value == '空调和网络' and value.evidence_text == '能有空调和网络就好'
    from api.domain.rental_amenity_requirements import amenity_requirements

    assert any(item.feature == 'unsupported_amenity_component' for item in amenity_requirements(value.value))


@pytest.mark.parametrize('message', [
    '如果能有空调和网络就好，会怎样？',
    '广告写“能有空调和网络就好”。',
    '不是能有空调和网络就好。',
    '能有空调和网络就好吗？',
])
def test_literal_amenity_framing_does_not_drop_original_nonactual_scope(message):
    patch = PreferencePatch(base_revision=0, operations=[{
        'op': 'set', 'field': 'amenities', 'value': '空调和网络', 'strength': 'hard',
        'source_message_id': 'current', 'evidence_text': '能有空调和网络就好',
    }])
    with pytest.raises(ValueError):
        apply_model_preference_patch(PreferenceState(), patch, client_message_id='current',
                                     user_message=message, proposed_profile=None)
