"""Original N first proposals: complete message and strict sole-writer proof."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_followthrough import valid_pause_quote, valid_resume_quote
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_progressive import RentalTaskState
from api.services.conversation_tools import ConversationTools

CASES = json.loads((Path(__file__).parent / 'fixtures/original_limited_N_first_proposals.json').read_text())


@pytest.mark.parametrize('index', [1, 2, 7])
def test_original_current_resume_quotes_bind_without_full_schema_retry(index):
    case = CASES[index]
    proposal = case['initial_proposal']['task_context']
    assert proposal['control'] == 'resume'
    assert valid_resume_quote(proposal['control_quote'], case['message'])


def test_original_maintained_negative_search_is_a_durable_restrictive_control():
    case = CASES[6]
    assert valid_pause_quote('继续保持不搜索', case['message'])


@pytest.mark.parametrize('index', [1, 4])
def test_whole_original_need_proposal_passes_both_resolution_and_cumulative_strict_writer(index):
    case = CASES[index]
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=case['message'], message_id='current', user_id=uuid4(), task_id=uuid4(),
        task_protocol='rental-task-context-v2')
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2',
        owner_id=str(tools.user_id), task_id=str(tools.task_id), run_id=str(uuid4()),
        message_id='current', epoch=0, base_revision=0)
    resolution = resolve_need_changes(RentalNeedChanges.model_validate(case['initial_proposal']['changes']),
        tools.message, prior_state=tools.original, **tools.current_renter_actor_binding())
    checked = tools.validated_requirement_resolution(resolution)
    assert not checked.rejected_targets, checked.issues
    assert checked.accepted_action is not None
    tools.execute(checked.accepted_action, session=None, provider=None)
    values = {item.field.value: item.value for item in tools.state.values}
    assert values['cooking.required'] is False
    assert values['private_bathroom.required'] is False
    assert values['policy.visitors'] == 'not_required'
    assert values['landlord_resident.accepted'] is True
    assert values['household.occupants'] == (1 if index == 1 else 2)
    if index == 1:
        assert 'budget.max_monthly_sgd' not in values
    else:
        assert values['budget.max_monthly_sgd'] == 2100


def test_original_explicit_open_budget_source_browse_is_not_personal_fit():
    from api.domain.rental_readiness import explicit_ad_browsing
    assert explicit_ad_browsing(CASES[1]['message'])


@pytest.mark.parametrize('text', [
    '如果现在可以恢复，就先问我。', '朋友说：“现在可以恢复”。',
    '不要恢复查房。', '可以恢复查房了吗？', '现在可以恢复，但不要查房。',
    '如果预算够，现在可以恢复，先看实际广告。',
])
def test_current_resume_never_drops_source_question_or_restrictive_scope(text):
    from api.domain.rental_followthrough import resume_control_spans
    assert not tuple(resume_control_spans(text))


@pytest.mark.parametrize('text', ['我已经查房了', '我自己查房', '朋友已经查房了', '我查房'])
def test_declarative_checking_is_not_current_resumption_permission(text):
    assert not valid_resume_quote(text, text)


@pytest.mark.parametrize('text', [
    '如果我不带朋友来，厨房和独立浴室都不是必须。',
    '朋友说我不带朋友来，厨房和独立浴室都不是必须。',
    '广告写着不带朋友来，厨房和独立浴室都不是必须。',
    '我不是说不带朋友来，厨房和独立浴室都不是必须。',
    '“我不带朋友来，厨房和独立浴室都不是必须”。',
])
def test_optional_projection_keeps_whole_source_and_modality(text):
    from api.domain.cooking_need import cooking_requirement_evidence
    from api.domain.room_requirement_proof import room_requirement_evidence
    assert not cooking_requirement_evidence(text)
    assert not room_requirement_evidence(text)


@pytest.mark.parametrize('text', [
    '做饭或者独卫必须有一个', '不需要做饭或游泳池',
    '不需要做饭或独卫但必须独卫', '不需要做饭或',
])
def test_optional_operand_projection_requires_closed_signed_predicate(text):
    from api.domain.room_requirement_proof import optional_requirement_operands
    assert not optional_requirement_operands(text)
