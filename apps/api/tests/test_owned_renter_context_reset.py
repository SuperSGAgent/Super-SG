"""Original SYS02/15: requester is not renter; reset cannot inherit old actor."""
import pytest
from test_owned_renter_context import H1, IDENTITY

from api.domain.preferences import grounded_rental_profile
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.renter_actor import bind_renter_actor_context, renter_assertion


def bound(message):
    return bind_renter_actor_context(reports=(H1,message),current_message=message,owned_context=IDENTITY)


def test_explicit_requester_profile_cannot_bypass_actual_renter_context():
    message = '我在办公室工作。'
    context = bound(message)
    assert context.actor_label == '爸爸'
    assert renter_assertion(message,0,len(message)-1,actor_context=context) is None
    assert not grounded_rental_profile('professional',message,quote='我在办公室工作',span=(0,len(message)-1),actor_context=context)
    with pytest.raises(ValueError):
        RentalNeedChanges(profile='professional',evidence_clauses={'profile':0}).to_action(message,
            actor_context=context,owned_context=IDENTITY)
    # The preexisting no-context grammar is not weakened or globally disabled.
    assert grounded_rental_profile('professional',message)


def test_same_call_reset_cannot_reuse_father_to_authorize_bare_he():
    message = '重新开始找房。他在办公室工作。'
    context = bound(message)
    assert context.actor_label == '爸爸'
    with pytest.raises(ValueError):
        RentalNeedChanges(reset_search=True,reset_context_clause=0,profile='professional',
            evidence_clauses={'profile':1}).to_action(message,actor_context=context,owned_context=IDENTITY)


def test_reset_keeps_actual_current_self_profile_positive_and_original_span():
    message = '重新开始找房。我在办公室工作。'
    call = RentalNeedChanges(reset_search=True,reset_context_clause=0,profile='professional',
        evidence_clauses={'profile':1}).to_action(message,actor_context=bound(message),owned_context=IDENTITY)
    assert call.profile == 'professional' and call.reset_search and call.reset_quote == '重新开始找房'


def test_reset_can_establish_explicit_new_renter_from_current_message_only():
    message = '重新开始找房。实际入住的人是爸爸，他在办公室工作。'
    call = RentalNeedChanges(reset_search=True,reset_context_clause=0,profile='professional',
        evidence_clauses={'profile':2}).to_action(message,actor_context=bound(message),owned_context=IDENTITY)
    assert call.profile == 'professional' and call.reset_search


def test_reset_must_validate_original_foreign_context_before_rebinding():
    message = '重新开始找房。我在办公室工作。'
    with pytest.raises(ValueError,match='BINDING_MISMATCH'):
        RentalNeedChanges(reset_search=True,reset_context_clause=0,profile='professional',
            evidence_clauses={'profile':1}).to_action(message,actor_context=bound(message),
                owned_context={**IDENTITY,'task_id':'foreign'})
