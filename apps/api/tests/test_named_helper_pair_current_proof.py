"""Named coordination needs explicit couple residence AND poster exclusion."""
import pytest

from api.domain.renter_actor import bind_renter_actor_context, renter_assertion

HELPER = '我在帮叔叔和婶婶了解房间，他们夫妻两个人搬，我不会住。'
CURRENT = '他们不要求独卫，能与屋主同住。'


def binding(role_report, message=CURRENT):
    return bind_renter_actor_context(reports=(role_report, message), current_message=message,
        owned_context={'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'current'})


def test_three_original_proofs_bind_literal_pair_and_omitted_current_subject_not_the_poster():
    context = binding(HELPER)
    assert context.actor_label == '叔叔和婶婶' and not context.inheritance_blocked
    for quote in ['他们不要求独卫', '能与屋主同住']:
        start = CURRENT.index(quote)
        proof = renter_assertion(CURRENT, start, start + len(quote), actor_context=context)
        assert proof is not None and proof.actor == '叔叔和婶婶'
    poster = '我不要求独卫。'
    assert renter_assertion(poster, 0, len(poster)-1, actor_context=binding(HELPER, poster)) is None


@pytest.mark.parametrize('report', [
    HELPER.replace('他们夫妻两个人搬', '他们两个人搬'),
    HELPER.replace('他们夫妻两个人搬', '他们是同事'),
    HELPER.replace('，我不会住', ''),
    HELPER.replace('叔叔和婶婶', '叔叔或婶婶'),
    HELPER.replace('叔叔和婶婶', '叔叔和婶婶和朋友'),
    HELPER.replace('，我不会住', '，朋友也会入住，我不会住'),
    '以前' + HELPER,
    '假如' + HELPER,
    '广告说：“' + HELPER + '”',
    HELPER + '以上只是广告里的例子，不代表实际入住安排。',
    HELPER + '这只是我朋友的情况。',
    HELPER + '这只是一个假设。',
    HELPER + '不过那是以前的事。',
])
def test_coordination_alone_or_invalidated_role_cannot_bind_plural_renter(report):
    context = binding(report)
    quote = '他们不要求独卫'
    assert renter_assertion(CURRENT, 0, len(quote), actor_context=context) is None


@pytest.mark.parametrize('tail', ['这只是我朋友的情况。', '这只是一个假设。', '不过那是以前的事。'])
def test_original_postposed_helper_retraction_counterexamples_reject_actual_writer_delta(tail):
    from uuid import uuid4

    from api.domain.conversation_agent import ConversationContext
    from api.domain.preferences import PreferenceState
    from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
    from api.domain.rental_progressive import RentalTaskState
    from api.services.conversation_tools import ConversationTools
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=CURRENT,
        message_id='current', user_id=uuid4(), task_id=uuid4(), task_protocol='rental-task-context-v2')
    tools.user_reports = (HELPER + tail, CURRENT)
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id=str(tools.user_id),
        task_id=str(tools.task_id), run_id=str(uuid4()), message_id='current', epoch=0, base_revision=0)
    raw = RentalNeedChanges(private_bathroom_required=False, landlord_cohabitation_accepted=True,
        evidence_clauses={'private_bathroom_required': 0, 'landlord_cohabitation_accepted': 1})
    resolution = resolve_need_changes(raw, CURRENT, prior_state=tools.original,
        **tools.current_renter_actor_binding())
    checked = tools.validated_requirement_resolution(resolution)
    assert {target.field for target in checked.rejected_targets} >= {
        'private_bathroom.required', 'landlord_resident.accepted'}
    assert checked.accepted_action is None
    assert not tools.state.values and not tools.patch.operations
