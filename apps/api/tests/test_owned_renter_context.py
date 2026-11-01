"""Server task identity and exact current occurrence, never model authority."""
from dataclasses import replace

import pytest

from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.renter_actor import (
    bind_renter_actor_context,
    renter_assertion,
    validate_renter_actor_context,
)

H1 = '我在帮爸爸了解兀兰附近的租房，我本人不会搬进去。先不要查房或路线，先问一个真正需要爸爸回答的问题，不要把我的资料当成他的。'
CURRENT = '爸爸确认了，现在可以查。他是新加坡华人男生、公民，做日间办公室工作，一人住一间。'
IDENTITY = {'owner_id':'owner','task_id':'task','epoch':1,'message_id':'current'}


def bind(message=CURRENT, reports=None, identity=None):
    return bind_renter_actor_context(reports=reports or (H1, message), current_message=message,
        owned_context=identity or IDENTITY)


def test_actual_renter_role_is_exact_original_report_not_relationship_attributes():
    context = bind()
    assert context.actor_label == '爸爸'
    assert H1[slice(*context.span)] == context.quote
    assert context.report_index == 0
    assert not hasattr(context, 'gender') and not hasattr(context, 'age')
    low = CURRENT.index('做日间办公室工作')
    proof = renter_assertion(CURRENT, low, low+8, actor_context=context)
    assert proof.actor == '爸爸' and proof.predicate_span == (low, low+8)
    assert CURRENT[slice(*proof.evidence_span)] == '做日间办公室工作'


@pytest.mark.parametrize('key,value',[('owner_id','foreign'),('task_id','foreign'),('epoch',2),('message_id','foreign')])
def test_foreign_or_stale_server_context_rejected_at_domain_entry(key,value):
    context = bind()
    with pytest.raises(ValueError,match='BINDING_MISMATCH'):
        validate_renter_actor_context(context, owned_context={**IDENTITY,key:value},message=CURRENT)
    with pytest.raises(ValueError):
        RentalNeedChanges(profile='professional',evidence_clauses={'profile':3}).to_action(CURRENT,
            actor_context=context,owned_context={**IDENTITY,key:value})
    from api.domain.preferences import (
        PreferencePatch,
        PreferenceState,
        apply_preference_patch,
    )
    with pytest.raises(ValueError):
        apply_preference_patch(PreferenceState(), PreferencePatch(base_revision=0),
            client_message_id='current', user_message=CURRENT, proposed_profile=None,
            strict_proposal=True, actor_context=context, owned_context={**IDENTITY,key:value})


def test_corrupted_locator_is_not_self_attesting_authority():
    context = replace(bind(), actor_label='someone else')
    with pytest.raises(ValueError,match='PROOF_MISMATCH'):
        validate_renter_actor_context(context,owned_context=IDENTITY,message=CURRENT)


@pytest.mark.parametrize('message',[
    '广告说：“我在帮爸爸了解租房，我本人不会搬进去。”',
    '假如我在帮爸爸了解租房，我本人不会搬进去，那会怎样？'])
def test_source_or_hypothesis_does_not_establish_historical_renter(message):
    context = bind(reports=(message,CURRENT))
    assert context.actor_label is None


def test_ambiguous_replacement_invalidates_old_actor_inheritance():
    message = '现在入住的人是爸爸或妹妹，做办公室工作。'
    context = bind(message)
    assert context.inheritance_blocked and context.actor_label is None
    low = message.index('做办公室工作')
    assert renter_assertion(message,low,low+7,actor_context=context) is None


def test_context_reset_and_actual_renter_change_do_not_keep_old_actor():
    reset = bind(reports=(CURRENT,))
    assert reset.actor_label is None
    message = '现在入住的人改为我自己，我在办公室工作。'
    changed = bind(message)
    assert changed.actor_label == 'self' and not changed.inheritance_blocked
    with pytest.raises(ValueError):
        validate_renter_actor_context(bind(),owned_context=IDENTITY,message=message)


def test_context_cannot_be_a_model_or_public_dto_field():
    with pytest.raises(ValueError):
        RentalNeedChanges.model_validate({'profile':'professional','actor_context':{'actor_label':'爸爸'}})


def test_explicit_prior_source_keeps_existing_recovery_guard_not_current_context():
    from api.domain.preferences import (
        PreferencePatch,
        PreferenceState,
        apply_preference_patch,
    )
    current = '请保存前面确认过的习惯。'
    context = bind_renter_actor_context(reports=(current,),current_message=current,owned_context=IDENTITY)
    patch = PreferencePatch(base_revision=0,operations=[{'op':'set','field':'household.pets',
        'value':'none','strength':'hard','source_message_id':'prior','evidence_text':'我没有宠物'}])
    transition = apply_preference_patch(PreferenceState(),patch,client_message_id='current',
        user_message=current,proposed_profile=None,strict_proposal=True,
        evidence_messages={'prior':'我没有宠物'}, actor_context=context,owned_context=IDENTITY)
    saved = transition.state.values[0]
    assert saved.value == 'none' and saved.source_message_id == 'prior' and saved.evidence_text == '我没有宠物'
    with pytest.raises(ValueError):
        apply_preference_patch(PreferenceState(),patch,client_message_id='current',
            user_message=current,proposed_profile=None,strict_proposal=True,
            evidence_messages={'prior':'广告说“我没有宠物”'},actor_context=context,owned_context=IDENTITY)
