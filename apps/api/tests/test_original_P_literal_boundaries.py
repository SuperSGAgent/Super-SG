"""Immutable P first failures become development evidence, never a new first."""
import pytest

from api.domain.rental_followthrough import current_response_occurrence
from api.domain.rental_progressive import bind_task_proposal_v2
from api.domain.renter_actor import bind_renter_actor_context, renter_assertion

SOURCE = ('只核对上一份结果里的第一条广告：它的月租对应哪种房间、几个人？'
          '如果原文另列两人报价，请把适用人数分开说明；没写的就说还不能确认。')
HELPER = ('我在帮爸爸找房，我自己不会入住。爸爸是实际入住人，只有他一个人住。'
          '他63岁，是新加坡华人男士，在 Toa Payoh MRT 附近工作，'
          '想租合租住房里自己用的一间卧室，每月房租最多1950新币，下个月入住，准备租一年。'
          '他不吸烟，没有宠物，不接待访客，可以不做饭，不要求独卫，也接受房东同住。'
          '请按爸爸的条件实际查房，比较广告报价和规定，不用查询交通路线。')
IDENTITY = {'owner_id': 'o', 'task_id': 't', 'message_id': 'm', 'epoch': 0}


def actor(message):
    return bind_renter_actor_context(reports=(message,), current_message=message,
        owned_context=IDENTITY)


@pytest.mark.parametrize('quote', [SOURCE, SOURCE[SOURCE.index('它的'):],
    SOURCE[:SOURCE.index('；')]])
def test_original_three_rejected_proposals_bind_current_communication_only(quote):
    bound = bind_task_proposal_v2({'version': 'rental-task-context-v2', 'goals': [{
        'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
        'quote': quote, 'listing_ids': ['a42cdc30-44e1-452b-a603-e85700480af2'],
        'original_text': True}]}, message=SOURCE)
    start = SOURCE.index(quote)
    assert bound.goals[0].span == (start, start + len(quote))
    assert bound.control == 'unchanged'


@pytest.mark.parametrize('condition', ['原文另列两人报价', '广告另列家具', '来源列出押金'])
def test_source_content_listing_is_response_not_world_adoption(condition):
    message = f'如果{condition}，请把适用人数分开说明。'
    assert current_response_occurrence(message, message, (0, len(message))) is not None


@pytest.mark.parametrize('prefix', ['朋友说：', '广告写：“', '假设以后有人问：', '不要问：'])
def test_new_content_verb_cannot_escape_noncurrent_frame(prefix):
    message = prefix + SOURCE
    start = len(prefix)
    assert current_response_occurrence(message, SOURCE, (start, len(message))) is None


def test_original_nonresident_helper_has_explicit_actor_and_literal_predicates():
    context = actor(HELPER)
    assert context.actor_label == '爸爸' and not context.inheritance_blocked
    assert context.quote == '爸爸是实际入住人'
    for quote in ['只有他一个人住', '每月房租最多1950新币', '没有宠物',
                  '不接待访客', '可以不做饭', '不要求独卫', '也接受房东同住']:
        start = HELPER.index(quote)
        proof = renter_assertion(HELPER, start, start + len(quote), actor_context=context)
        assert proof is not None and proof.actor == '爸爸'
    start = HELPER.index('我自己不会入住')
    assert renter_assertion(HELPER, start, start + len('我自己不会入住'), actor_context=context) is None


@pytest.mark.parametrize('declaration', ['假设爸爸是实际入住人', '爸爸不是实际入住人',
    '朋友说爸爸是实际入住人', '“爸爸是实际入住人”', '爸爸或妹妹是实际入住人'])
def test_copular_role_does_not_create_unproved_identity(declaration):
    message = declaration + '。他没有宠物。'
    context = actor(message)
    assert context.actor_label is None


@pytest.mark.parametrize('name', ['爸爸', '妹妹', '张先生'])
def test_copular_role_is_grammar_not_relationship_inference(name):
    message = f'{name}是实际入住人。他没有宠物。'
    context = actor(message)
    assert context.actor_label == name
    assert not hasattr(context, 'gender') and not hasattr(context, 'age')


def test_original_helper_typed_seven_needs_keep_literal_evidence_and_values():
    from api.domain.rental_need_changes import RentalNeedChanges

    changes = RentalNeedChanges.model_validate({
        'occupants': 1, 'budget_ceiling_sgd': 1950, 'pets': '没有宠物',
        'visitors_policy': 'not_required', 'cooking_required': False,
        'private_bathroom_required': False, 'landlord_cohabitation_accepted': True,
        'evidence_clauses': {'occupants': 3, 'budget_ceiling_sgd': 8, 'pets': 12,
            'visitors_policy': 13, 'cooking_required': 14, 'private_bathroom_required': 15,
            'landlord_cohabitation_accepted': 16}})
    action = changes.to_action(HELPER, actor_context=actor(HELPER), owned_context=IDENTITY)
    values = {op.f: op.v for op in action.operations}
    assert values == {'household.occupants': 1, 'budget.max_monthly_sgd': 1950,
        'household.pets': 'none', 'policy.visitors': 'not_required',
        'cooking.required': False, 'private_bathroom.required': False,
        'landlord_resident.accepted': True}


@pytest.mark.parametrize('message', [
    '爸爸是实际入住人。妹妹一个人住。',
    '爸爸是实际入住人。假设只有他一个人住。',
    '爸爸是实际入住人。朋友说只有他一个人住。',
    '爸爸是实际入住人。“只有他一个人住”。',
    '我就是实际入住人。只有他一个人住。',
    '实际入住人是爸爸和妈妈。只有他一个人住。',
    '我自己不会入住。只有他一个人住。',
])
def test_proved_actor_cannot_own_foreign_or_nonactual_count(message):
    quote = '妹妹一个人住' if '妹妹' in message else '只有他一个人住'
    start = message.index(quote)
    assert renter_assertion(message, start, start + len(quote), actor_context=actor(message)) is None


@pytest.mark.parametrize('message', [
    '如果两人入住，请把适用人数分开说明。',
    '不要把适用人数分开说明。',
    '朋友说请把适用人数分开说明。',
])
def test_disposal_object_does_not_skip_world_premise_denial_or_other_actions(message):
    assert current_response_occurrence(message, message, (0, len(message))) is None


@pytest.mark.parametrize('message', [
    '请把房查好然后把适用人数分开说明。',
    '请把房查好并把适用人数分开说明。',
    '请把房源联系好再把适用人数分开说明。',
    '请把房查好并将适用人数分开说明。',
    '请把房查好后分开说明。',
    '请把房源联系好后分开说明。',
    '请把房查好后按人数分开说明。',
    '请把房源联系好后按人数分开说明。',
    '请把调查做完分开说明。',
    '请把房查好了分开说明。',
    '请把房源筛选出来分开说明。',
    '请把房源找出来分开说明。',
    '请把房源查清楚分开说明。',
    '请把房源找出分开说明。',
    '请把房源搜到分开说明。',
])
def test_disposal_communication_projection_cannot_skip_an_independent_action(message):
    from api.domain.rental_followthrough import valid_response_request_quote

    # Existing ordinary current-act provenance may carry an actual action;
    # this response-only projection must not classify that whole action away.
    assert not valid_response_request_quote(message, message, span=(0, len(message)))


@pytest.mark.parametrize('message', ['请把适用人数分开说明。',
    '请把售后费用分开说明。', '请把原文写好的金额分开说明。',
    '请把已写明的金额和适用人数分别说明。', '请把原文查清楚的条件分开说明。',
    '请把已查好的信息分开说明。'])
def test_disposal_nominal_objects_do_not_become_result_or_sequence_clauses(message):
    from api.domain.rental_followthrough import valid_response_request_quote

    assert valid_response_request_quote(message, message, span=(0, len(message)))


@pytest.mark.parametrize('message', ['别把适用人数分别说明。',
    '不要把适用人数分别说明。', '请分别别说明费用。'])
def test_distribution_manner_does_not_cancel_an_actual_prohibition(message):
    from api.domain.rental_followthrough import valid_response_request_quote

    assert not valid_response_request_quote(message, message, span=(0, len(message)))


@pytest.mark.parametrize('message', ['请把房源找出来分开说明。',
    '请把房查好后分开说明。', '请把适用人数分开说明。'])
def test_closed_nominal_projection_does_not_modify_ordinary_current_act(message):
    from api.domain.rental_selection import current_user_request_occurrence

    assert current_user_request_occurrence(message, message, (0, len(message)), personal_execution=False)


@pytest.mark.parametrize('target', ['他们', '她们', '一家人', '全家', '两个人', '三个人', '夫妻', '父母'])
def test_plural_actor_cannot_supply_singular_pronoun_proof_or_write_one(target):
    from api.domain.preferences import (
        PreferencePatch,
        PreferencePatchError,
        PreferenceState,
        apply_preference_patch,
    )

    message = f'{target}是实际入住人。只有他一个人住。'
    context = actor(message)
    quote = '只有他一个人住'
    start = message.index(quote)
    assert renter_assertion(message, start, start + len(quote), actor_context=context) is None
    patch = PreferencePatch(base_revision=0, operations=[{'op': 'set',
        'field': 'household.occupants', 'value': 1, 'strength': 'hard',
        'source_message_id': 'm', 'evidence_text': quote}])
    with pytest.raises(PreferencePatchError):
        apply_preference_patch(PreferenceState(), patch, client_message_id='m', user_message=message,
            proposed_profile=None, strict_proposal=True, actor_context=context, owned_context=IDENTITY)
