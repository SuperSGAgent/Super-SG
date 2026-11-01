"""A canonical source question may precede a server contact suffix, not forged prose."""
import pytest
from test_rental_task_v2_source_browse_delivery import typed_browse

from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_completion import finalize_task_turn, intake_answer
from api.services.rental_source_browse import is_canonical_source_browse, source_browse


@pytest.mark.parametrize('contact', [False, True])
def test_exact_unique_source_question_span_survives_legitimate_auxiliaries(contact):
    tools, rows = typed_browse(contact=contact)
    question = intake_answer(tools).reply
    canonical = source_browse(tools, listing_ids=tuple(row.listing_id for row in rows))
    answer, _, proof = finalize_task_turn(tools)
    delivered = tools._canonical_intake_delivery
    assert answer == canonical and is_canonical_source_browse(answer, tools)
    assert answer.reply.count(question) == 1 and proof['status'] == 'delivered'
    requirement, text, start = delivered
    assert requirement.kind == 'budget' and text == question
    assert answer.reply[start:start + len(text)] == text
    if contact:
        assert start + len(text) < len(answer.reply) and '每月总费用' in answer.reply[start + len(text):]


@pytest.mark.parametrize('contact', [False, True])
def test_repeated_question_inside_advertisement_cannot_mint_owned_question_proof(contact):
    tools, rows = typed_browse(contact=contact)
    from test_rental_progressive_contract import state

    from api.domain.preference_identity import state_identity
    tools.state = state(('budget.max_monthly_sgd', 1580, 'hard', '预算1580'))
    tools.search_identity = state_identity(tools.state)
    question = intake_answer(tools).reply
    rows[0].description += '\n' + question
    canonical = source_browse(tools, listing_ids=tuple(row.listing_id for row in rows))
    answer, _, proof = finalize_task_turn(tools)
    delivered = tools._canonical_intake_delivery
    assert answer == canonical and is_canonical_source_browse(answer, tools)
    assert answer.reply.count(question) == 2 and proof['status'] == 'delivered'
    assert delivered is None


@pytest.mark.parametrize('damage', ['append_fit', 'alter_contact', 'append_question'])
def test_source_question_reuse_does_not_weaken_exact_source_or_auxiliary_verification(damage):
    tools, _ = typed_browse(contact=True)
    answer, _, _ = finalize_task_turn(tools)
    if damage == 'append_fit':
        changed = answer.reply + '普通房900/月已经适合你。'
    elif damage == 'alter_contact':
        changed = answer.reply.replace('每月总费用', '已经确认全部费用')
    else:
        changed = answer.reply + '\n' + intake_answer(tools).reply
    forged = answer.model_copy(update={'reply': changed})
    assert not is_canonical_source_browse(forged, tools)
    if damage == 'append_fit':
        with pytest.raises(ValueError):
            validate_answer(bind_execution_evidence(forged, tools), tools)
