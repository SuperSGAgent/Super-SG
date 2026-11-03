"""Frozen F1/F3 original proposals: actual ownership, not repair by omission."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState, grounded_rental_profile
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_progressive import RentalTaskState
from api.services.conversation_tools import ConversationTools

CASES = json.loads((Path(__file__).parent / 'fixtures/fresh_current_need_actual_proposals.json').read_text())


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['id'])
@pytest.mark.parametrize('key', ['initial_changes', 'correction_changes'])
def test_original_proposal_saves_professional_and_signed_choices_without_correction_loop(case, key):
    prior = PreferenceState()
    tools = ConversationTools(ConversationContext(preferences=prior), message=case['message'],
        message_id='current', user_id=uuid4(), task_id=uuid4(), task_protocol='rental-task-context-v2')
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id=str(tools.user_id),
        task_id=str(tools.task_id), run_id=str(uuid4()), message_id='current', epoch=0, base_revision=0)
    resolution = resolve_need_changes(RentalNeedChanges.model_validate(case[key]), tools.message,
        prior_state=prior, **tools.current_renter_actor_binding())
    checked = tools.validated_requirement_resolution(resolution)
    assert not checked.rejected_targets, checked.issues
    assert checked.accepted_action is not None
    tools.execute(checked.accepted_action, session=None, provider=None)
    assert tools.profile.value == 'professional'
    values = {value.field.value: value.value for value in tools.state.values}
    assert values['policy.visitors'] == 'not_required'
    if case['id'] == 'F1' or key == 'initial_changes':
        assert values['cooking.required'] is False
    if key == 'initial_changes':
        assert values['budget.max_monthly_sgd'] == (2500 if case['id'] == 'F1' else 2000)
        assert values['household.occupants'] == 1
        assert values['rental.privacy'] == 'private_room'


@pytest.mark.parametrize('message', [
    '我不是上班族。', '我想成为上班族。', '我以前是上班族。',
    '我可能是上班族。', '假如我是上班族。', '广告说：“我是上班族。”',
    '朋友是上班族，不是我。', '我是想当新加坡人上班族。',
    '我是25岁的新加坡华人男上班族。这只是我朋友的情况，不代表我的实际情况。',
])
def test_nominal_profile_does_not_drop_negative_future_historical_or_source_scope(message):
    assert not grounded_rental_profile('professional', message)


@pytest.mark.parametrize('message', [
    '我不接待访客。', '我不抽烟、没有宠物、不接待访客。',
])
def test_visitors_not_required_is_behavior_not_a_property_guest_ban(message):
    from api.domain.rental_user_choices import project_user_choices
    facts = project_user_choices((message,))
    assert any(f.topic == 'visitors' and f.value == 'not_required' for f in facts)


@pytest.mark.parametrize('message', [
    '广告说：“我不接待访客。”', '如果我不接待访客呢？', '我以前不接待访客。',
    '我不接受不接待访客的规定。', '朋友不接待访客，不是我。',
    '我在前台工作，不接待人。',
])
def test_new_visitor_verb_cannot_shed_qualifiers(message):
    from api.domain.rental_user_choices import project_user_choices
    assert not any(f.topic == 'visitors' and f.value == 'not_required' for f in project_user_choices((message,)))


@pytest.mark.parametrize('message', ['我可以不做饭。', '我是实际入住者，可以不做饭。'])
def test_explicit_optional_cooking_is_not_a_required_property_ban(message):
    from api.domain.cooking_need import cooking_requirement_evidence
    proof = cooking_requirement_evidence(message.rstrip('。'), report=message)
    assert proof and all(not p.required and p.minimum is None for p in proof)


@pytest.mark.parametrize('message', [
    '广告说：“我可以不做饭。”', '如果我可以不做饭呢？', '我以前可以不做饭。',
    '我不能不做饭。', '我不接受不做饭。', '我可以不做饭，但我必须能做饭。',
])
def test_optional_cooking_does_not_erase_modality_opposing_current_need_or_source(message):
    from api.domain.cooking_need import cooking_requirement_evidence
    assert not any(not p.required for p in cooking_requirement_evidence(message, report=message))
