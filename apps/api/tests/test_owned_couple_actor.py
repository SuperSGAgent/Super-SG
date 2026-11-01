"""A precise actual couple role needs three proofs, not a free plural token."""
import pytest
from test_room_boolean_relations import write

from api.domain.renter_actor import bind_renter_actor_context, renter_assertion

IDENTITY = {'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'current'}
PRIOR = '我在帮表姐和她先生找房，他们夫妻两个人搬，我这个男帮忙者不入住。'
CURRENT = '他们能和屋主住、共用浴室。'


def bind(prior=PRIOR, message=CURRENT):
    return bind_renter_actor_context(reports=(prior, message), current_message=message,
        owned_context=IDENTITY)


@pytest.mark.parametrize('denial', ['我不入住', '我这个男帮忙者不入住', '我这位女帮忙者不会住'])
def test_exact_pair_role_rebuilds_without_inventing_demographics_or_need_values(denial):
    prior = '我在帮表姐和她先生找房，他们夫妻两个人入住，' + denial + '。'
    context = bind(prior)
    assert context.actor_label == '表姐和她先生' and not context.inheritance_blocked
    assert prior[slice(*context.span)] == context.quote
    assert not hasattr(context, 'occupants') and not hasattr(context, 'gender')
    assert renter_assertion(CURRENT, 0, len(CURRENT)-1, actor_context=context).actor == context.actor_label


@pytest.mark.parametrize('field,value', [('landlord_resident.accepted', True), ('private_bathroom.required', False)])
def test_current_plural_consumes_owned_actual_group_for_separate_boolean_writer(field, value):
    saved = write(CURRENT, field, value, quote=CURRENT[:-1], reports=(PRIOR,)).values[0]
    assert saved.value is value
    assert CURRENT[slice(*saved.evidence_span)] == saved.evidence_text


@pytest.mark.parametrize('prior', [
    '我在帮表姐和她先生找房，我不入住。',
    '我在帮表姐和她先生找房，他们夫妻两个人搬。',
    '我在帮表姐或她先生找房，他们夫妻两个人搬，我不入住。',
    '我在帮表姐和朋友找房，另有夫妻两个人搬，我不入住。',
    '我在帮表姐和她先生及朋友找房，他们夫妻两个人搬，我不入住。',
    '我在帮表姐和她先生找房，如果他们夫妻两个人搬，我不入住。',
    '房东说：我在帮表姐和她先生找房，他们夫妻两个人搬，我不入住。',
    '广告写着“我在帮表姐和她先生找房，他们夫妻两个人搬，我不入住”。',
    '以前我在帮表姐和她先生找房，他们夫妻两个人搬，我不入住。',
    '我在帮表姐和她先生找房，他们可能夫妻两个人搬，我不入住。',
    '我在帮表姐和她先生找房，他们夫妻两个人搬，我不是不入住。',
    '我在帮表姐和她先生找房，他们夫妻两个人搬，朋友说我不入住。',
    '我在帮A和B找房，有两个人要搬，我不入住。',
    '我在帮表姐和她先生找房，他们夫妻两个人搬，我不入住；不过也可能是朋友入住。',
])
def test_partial_ambiguous_reported_or_nonactual_triad_never_binds_current_group(prior):
    context = bind(prior)
    assert context.actor_label is None
    with pytest.raises(ValueError):
        write(CURRENT, 'landlord_resident.accepted', True, reports=(prior,))


@pytest.mark.parametrize('message', [
    '如果他们能和屋主住、共用浴室就好了。',
    '房东说他们能和屋主住、共用浴室。',
    '我是帮忙者，我能和屋主住；他们还没决定。',
    '现在改为朋友一人入住，原来夫妻不搬了。他们能和屋主住。',
    '他们确认：另一对夫妻能和屋主住、共用浴室。',
])
def test_hypothesis_source_helper_or_changed_group_cannot_borrow_history(message):
    with pytest.raises(ValueError):
        write(message, 'landlord_resident.accepted', True, reports=(PRIOR,))


def test_unbound_plural_or_single_renter_cannot_supply_group_consent():
    for reports in ((), ('实际入住的是爸爸。',)):
        with pytest.raises(ValueError):
            write(CURRENT, 'landlord_resident.accepted', True, reports=reports)


@pytest.mark.parametrize('prefix', ['不是', '并不是', '昨天', '中介说：', '原文如下：',
    '我从未说过', '他刚刚告诉我：', '不是由'])
def test_complete_triad_cannot_shed_its_noncurrent_or_source_carrier(prefix):
    prior = prefix + '我在帮表姐和她先生找房，他们夫妻两个人搬，我不入住。'
    assert bind(prior).actor_label is None
    with pytest.raises(ValueError):
        write(CURRENT, 'landlord_resident.accepted', True, reports=(prior,))
