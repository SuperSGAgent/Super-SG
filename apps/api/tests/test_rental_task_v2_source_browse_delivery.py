"""Typed raw browsing remains useful without claiming personal suitability."""
from uuid import uuid4

import pytest
from test_rental_source_browse import browse_fixture
from test_task_purpose_v2_binding import proposal

from api.domain.conversation_agent import ConversationContext
from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.conversation_tools import ConversationTools
from api.services.rental_completion import finalize_task_turn
from api.services.rental_source_browse import is_canonical_source_browse, source_browse


def typed_browse(*, contact=False):
    fixture_tools, rows = browse_fixture()
    tools = ConversationTools(ConversationContext(preferences=fixture_tools.state),
        message=fixture_tools.message, message_id='current', user_id='owner',
        task_id=fixture_tools.task_id, task_protocol='rental-task-context-v2')
    tools.__dict__.update(fixture_tools.__dict__)
    tools.message = '请先给两条原始广告线索，再问最关键的一点。'
    value = proposal('请先给两条原始广告线索', 'source_browse', display_count=2)
    if contact:
        tools.message += '请再准备三个联系前问题。'
        value['goals'].extend(proposal('请再准备三个联系前问题', 'contact_preparation')['goals'])
    tools.task_protocol = 'rental-task-context-v2'
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id=str(tools.task_id), run_id=str(uuid4()), message_id='current', epoch=0, base_revision=0)
    context = bind_task_proposal_v2(value, message=tools.message)
    tools.task_state = state.accept_purpose(context, message=tools.message, owned_ids=(),
        owned_context={key: getattr(state, key) for key in ('owner_id','task_id','message_id','epoch')})
    return tools, rows


def test_actual_source_examples_and_material_question_without_personal_readiness():
    tools, rows = typed_browse()
    answer, _, proof = finalize_task_turn(tools)
    assert answer.listing_ids == tuple(row.listing_id for row in rows)
    assert '不是适合你的推荐' in answer.reply and '预算' in answer.reply
    assert '小房600/月' in answer.reply and '普通房单人900。' in answer.reply
    assert proof['status'] == 'delivered'
    assert not answer.travel_references and not answer.route_plans
    assert tools.state.values == ()
    assert is_canonical_source_browse(answer, tools)


def test_composed_contact_does_not_erase_raw_source_proof_or_authorize_extra_prose():
    tools, rows = typed_browse(contact=True)
    answer, _, proof = finalize_task_turn(tools)
    assert answer.listing_ids == tuple(row.listing_id for row in rows)
    assert '每月总费用' in answer.reply
    assert is_canonical_source_browse(answer, tools) and proof['status'] == 'delivered'
    forged = answer.model_copy(update={'reply': answer.reply + '普通房900/月已经适合你。'})
    assert not is_canonical_source_browse(forged, tools)
    with pytest.raises(ValueError):
        validate_answer(bind_execution_evidence(forged, tools), tools)


def test_lexical_preview_cannot_replace_the_missing_typed_authorization():
    tools, _ = typed_browse()
    tools.task_state = tools.task_state.model_copy(update={'purpose': None})
    assert source_browse(tools) is None
