"""The intake boundary consumes accepted state, not budget/market vocabulary."""
import pytest

from api.domain.conversation_agent import ConversationContext, UpdatePreferences
from api.domain.preferences import PreferenceState
from api.services.conversation_tools import ConversationTools
from api.services.rental_completion import (
    complete_intake_answer,
    intake_completion_policy,
)


def accepted_budget(amount, *, language='Chinese'):
    message = f'预算{amount}' if language == 'Chinese' else f'My budget is {amount}'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='current-budget')
    tools.response_language = language
    tools.execute(UpdatePreferences(tool='preferences.propose', operations=[{
        'f': 'budget.max_monthly_sgd', 'v': amount, 's': 'hard', 'q': message}]))
    return tools


@pytest.mark.parametrize('amount', [500, 1500, 3700])
@pytest.mark.parametrize('language', ['Chinese', 'English'])
def test_budget_progress_is_amount_independent_and_retains_language(amount, language):
    tools = accepted_budget(amount, language=language)
    before = tools.state.model_dump(mode='json')
    answer = complete_intake_answer(tools)
    assert str(amount) in answer.reply
    assert ('几个人入住' if language == 'Chinese' else 'How many people') in answer.reply
    assert not answer.listing_ids and not answer.citations and not answer.route_plans
    assert tools.state.model_dump(mode='json') == before


@pytest.mark.parametrize('control', ['response_requested', 'rejected_update', 'unapplied_update'])
def test_completion_cannot_hide_an_existing_current_obligation(control):
    tools = accepted_budget(500)
    assert complete_intake_answer(tools, **{control: True}) is None


def test_accepted_party_completes_core_intake_without_forcing_identity_question():
    tools = accepted_budget(500)
    current = ConversationTools(ConversationContext(preferences=tools.state),
        message='一个人', message_id='current-party')
    current.execute(UpdatePreferences(tool='preferences.propose', operations=[{
        'f': 'household.occupants', 'v': 1, 's': 'hard', 'q': '一个人'}]))
    assert complete_intake_answer(current) is None
    assert intake_completion_policy(current).missing_fields == ()


def test_missing_intake_does_not_invent_a_delta_from_previous_or_pending_text():
    current = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message='预算是什么意思？', message_id='factual')
    current.user_reports = ('预算500', '预算是什么意思？')
    assert complete_intake_answer(current) is None
    assert not current.patch.operations


@pytest.mark.parametrize('language', ['Chinese', 'English'])
@pytest.mark.parametrize('strength', ['soft', 'hard'])
def test_intake_receipt_goal_references_are_not_route_measurements(language, strength):
    from api.services.conversation_agent import validate_answer
    from api.services.requirement_receipts import requirement_receipt
    quote = '最好通勤30分钟' if strength == 'soft' else '通勤必须30分钟内'
    message = '预算500，' + quote
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='owned-budget-and-goal')
    tools.response_language = language
    tools.execute(UpdatePreferences(tool='preferences.propose', operations=[
        {'f': 'budget.max_monthly_sgd', 'v': 500, 's': 'hard', 'q': '预算500'},
        {'f': 'commute.max_minutes', 'v': 30, 's': strength, 'q': quote},
    ]))
    for answer in (requirement_receipt(tools), complete_intake_answer(tools)):
        validate_answer(answer, tools)
        assert len(answer.travel_references) == 1
        ref = answer.travel_references[0]
        assert ref.kind == 'user_goal' and ref.minutes == 30 and ref.source is None
        assert answer.reply[ref.reply_start:ref.reply_end] == ref.text
        assert not answer.listing_ids and not answer.citations
        if strength == 'soft':
            assert ('通勤偏好' if language == 'Chinese' else 'Commute preference') in answer.reply
    assert not tools.observations
