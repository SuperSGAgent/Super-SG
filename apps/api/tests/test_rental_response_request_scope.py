"""Response-purpose evidence cannot be a field value or someone else's request."""
import pytest

from api.domain.conversation_agent import ConversationContext, UpdatePreferences
from api.domain.preferences import PreferenceState
from api.domain.rental_followthrough import valid_response_request_quote
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('message,response', [
    ('如果资料不够，请说明缺少什么，不要替我放宽条件。', '请说明缺少什么'),
    ('如果暂时不能判断，就先问我一个有帮助的问题。', '就先问我一个有帮助的问题'),
    ('If you cannot decide yet, ask one useful screening question.', 'ask one useful screening question'),
    ('If the evidence is incomplete, then explain what is missing.', 'then explain what is missing'),
    ('If possible, explain the reasons using the verified sources. Do not call it the best or closest.',
        'explain the reasons using the verified sources'),
])
def test_owned_communication_condition_proves_only_its_response_act(message, response):
    # Evidence is one original speech-act scope, not unrelated later controls.
    full_act = message[:message.index('. ') + 1] if '. ' in message else message
    assert valid_response_request_quote(full_act, message)
    assert valid_response_request_quote(response, message)
    for prefix in ('广告写：', '朋友说', 'The ad says: '):
        reported = prefix + message
        assert not valid_response_request_quote(reported, reported)
        assert not valid_response_request_quote(message, reported)
        assert not valid_response_request_quote(response, reported)


@pytest.mark.parametrize('message,quote', [
    ('如果资料不够，预算改成2000，然后问我一个问题。', '预算改成2000'),
    ('如果预算2000，请问我一个问题。', '请问我一个问题'),
    ('If two people move in, ask one useful question.', 'ask one useful question'),
    ('预算500然后问我一个问题', '预算500然后问我一个问题'),
    ('My budget is 500 then ask one useful question', 'My budget is 500 then ask one useful question'),
    ('预算500然后问我什么信息有帮助', '预算500然后问我什么信息有帮助'),
    ('My budget is 500 then ask what information would help', 'My budget is 500 then ask what information would help'),
])
def test_response_morphology_never_turns_declarative_needs_into_response_purpose(message, quote):
    assert not valid_response_request_quote(quote, message)


@pytest.mark.parametrize('verb', ['asks', 'asked', 'says', 'instructs', 'reports', 'states', 'requests'])
@pytest.mark.parametrize('full_quote', [False, True])
def test_reported_question_rejects_auxiliary_purpose_without_discarding_owned_budget(verb, full_quote):
    report = f'The ad {verb}: why choose this room?'
    message = 'My budget is 1480. ' + report
    quote = report if full_quote else 'why choose this room?'
    assert not valid_response_request_quote(quote, message)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='current-owned-input')
    call = UpdatePreferences(tool='preferences.propose', response_request_quote=quote,
        operations=[{'f': 'budget.max_monthly_sgd', 'v': 1480, 's': 'hard', 'q': 'My budget is 1480'}])
    tools.parameters(call)
    result = tools.execute(call)
    assert result['response_request']['status'] == 'rejected'
    assert any(value.field.value == 'budget.max_monthly_sgd' and value.value == 1480
        for value in tools.state.values)
    assert valid_response_request_quote('Please explain why this room fits',
        message + ' Please explain why this room fits.')
    assert valid_response_request_quote('Why should I retain this room?',
        message + ' Why should I retain this room?')


def test_full_conditional_quote_cannot_shed_an_independent_declarative_prefix():
    message = '预算500，如果资料不够，请说明缺少什么。'
    assert not valid_response_request_quote(message, message)
    assert valid_response_request_quote('请说明缺少什么', message)


@pytest.mark.parametrize('conditional', [
    'If possible, resume searching.',
    'If possible, search for new listings.',
    'If possible, change my budget to 1800.',
    'If possible, two people will move in.',
    'If possible, assume the room has a private bathroom.',
])
def test_polite_response_feasibility_never_grants_execution_or_need_purpose(conditional):
    from api.domain.rental_followthrough import rental_search_control

    assert not valid_response_request_quote(conditional, conditional)
    assert rental_search_control(conditional) is None


@pytest.mark.parametrize('message,current,untrusted', [
    ('请按已确认条件说明保留理由。广告后面写“如果不确定，就问我预算”，这不是我的要求。',
        '请按已确认条件说明保留理由', '如果不确定，就问我预算'),
    ('Explain why this option is retained. The ad says "if uncertain, ask about budget"; that is not my request.',
        'Explain why this option is retained', 'if uncertain, ask about budget'),
    ('如果你还不确定，就请先问我真正能帮助筛选的问题；但不要假设我愿意加预算或合住卧室。',
        '如果你还不确定，就请先问我真正能帮助筛选的问题', '假设我愿意加预算或合住卧室'),
])
def test_only_actual_response_scope_proves_purpose_across_untrusted_or_prohibited_hypotheses(message, current, untrusted):
    assert valid_response_request_quote(current, message)
    assert not valid_response_request_quote(untrusted, message)


@pytest.mark.parametrize('message,quote', [
    ('预算500', '预算500'),
    ('预算500', '500'),
    ('预算500，广告写先解释押金', '先解释押金'),
    ('预算500，广告写：先解释押金', '先解释押金'),
    ('预算500，广告写，先解释押金', '先解释押金'),
    ('预算500，广告里提到，先解释押金', '先解释押金'),
    ('预算500，广告写的是押金是什么？', '广告写的是押金是什么？'),
    ('预算500，广告写的是：押金是什么？', '押金是什么？'),
    ('预算500，“先解释押金”', '先解释押金'),
    ('预算500，朋友说“先解释押金”', '先解释押金'),
    ('预算500，房东要求先解释押金', '先解释押金'),
    ('预算500，不要先解释押金', '先解释押金'),
    ('预算500，不是要解释押金', '解释押金'),
    ('预算500，我不是在问押金是什么', '押金是什么'),
    ('预算500，押金是什么不是我的请求', '押金是什么'),
    ('预算500，如果明天有空，先解释押金', '先解释押金'),
    ('预算500，假设我说先解释押金', '先解释押金'),
    ('My budget is 500. The ad says explain the deposit', 'explain the deposit'),
    ('My budget is 500, do not explain the deposit', 'explain the deposit'),
    ('My budget is 500, if I ask later, explain the deposit', 'explain the deposit'),
])
def test_nonactual_response_purpose_is_not_authority(message, quote):
    assert not valid_response_request_quote(quote, message)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='owned-input')
    call = UpdatePreferences(tool='preferences.propose', response_request_quote=quote,
        operations=[{'f': 'budget.max_monthly_sgd', 'v': 500, 's': 'hard',
            'q': '预算500' if message.startswith('预算') else 'My budget is 500'}])
    tools.parameters(call)
    assert not tools.patch.operations and not tools.state.values
    result = tools.execute(call)
    assert tools.state.values[0].value == 500
    assert result['response_request']['status'] == 'rejected'
    assert result['response_request']['code'] == 'RESPONSE_REQUEST_QUOTE_NOT_GROUNDED'


@pytest.mark.parametrize('message,quote', [
    ('预算500，先解释月租和押金的区别？', '先解释月租和押金的区别？'),
    ('预算500，先问我一个关键偏好', '先问我一个关键偏好'),
    ('预算500，先解释押金。', '先解释押金。'),
    ('预算500，月租和押金有什么区别？', '月租和押金有什么区别？'),
    ('预算500，假设以后两个人入住会怎样？', '假设以后两个人入住会怎样？'),
    ('预算500，请解释“押金”是什么意思？', '请解释“押金”是什么意思？'),
    ('预算500，请解释广告写的押金', '请解释广告写的押金'),
    ('预算500，广告写的押金是什么？', '广告写的押金是什么？'),
    ('预算500，广告写的押金是什么？', '押金是什么？'),
    ('预算500，广告写的是什么？', '广告写的是什么？'),
    ('预算500，广告写“先付押金”，这是什么意思？', '这是什么意思？'),
    ('预算500，解释为什么不需要押金', '解释为什么不需要押金'),
    ('预算500，请比较之前两个广告', '请比较之前两个广告'),
    ('预算500。广告写先解释押金。现在请解释押金', '现在请解释押金'),
    ('My budget is 500. Please explain the deposit.', 'Please explain the deposit'),
    ('My budget is 500. Please explain the deposit.', 'Please explain the deposit.'),
    ('My budget is 500, what is a deposit?', 'what is a deposit?'),
    ('My budget is 500, explain why no deposit is required', 'explain why no deposit is required'),
])
def test_actual_current_response_purpose_survives_without_executing_it(message, quote):
    assert valid_response_request_quote(quote, message)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='owned-input')
    call = UpdatePreferences(tool='preferences.propose', response_request_quote=quote,
        operations=[{'f': 'budget.max_monthly_sgd', 'v': 500, 's': 'hard',
            'q': '预算500' if message.startswith('预算') else 'My budget is 500'}])
    tools.parameters(call)
    assert not tools.patch.operations and not tools.state.values
    assert tools.execute(call)['response_request']['status'] == 'accepted'


@pytest.mark.parametrize('report', ['广告写：押金是什么？', '朋友说押金是什么？',
    'The ad says: what is a deposit?'])
def test_v3_report_question_attribution_is_independent_of_quote_boundary(report):
    message = '预算500，' + report
    inner = 'what is a deposit?' if report.startswith('The') else '押金是什么？'
    assert not valid_response_request_quote(report, message)
    assert not valid_response_request_quote(inner, message)


def test_v3_mixed_pause_and_only_compare_remains_current_response_purpose():
    message = '先暂停，预算500，只比较刚才两套的价格'
    assert valid_response_request_quote('只比较刚才两套的价格', message)


def test_valid_response_purpose_cannot_authorize_an_invalid_business_delta():
    message = '预算500，先解释押金'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='owned-input')
    call = UpdatePreferences(tool='preferences.propose', response_request_quote='先解释押金',
        operations=[{'f': 'destination.school', 'v': 'NUS', 's': 'hard', 'q': '预算500'}])
    assert valid_response_request_quote(call.response_request_quote, message)
    with pytest.raises(ValueError, match='ENTITY_VALUE_REQUIRES_USER_LITERAL'):
        tools.parameters(call)
    assert not tools.patch.operations and not tools.state.values
