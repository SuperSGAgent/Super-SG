"""Conversation language cannot be inferred from a neutral current reply."""
from types import SimpleNamespace

import pytest

from api.domain.conversation_language import response_language, tools_response_language


@pytest.mark.parametrize('neutral', ['500', '1500', 'ok', 'yes', 'NUS', 'Clementi', '1', 'continue'])
def test_neutral_reply_retains_chinese(neutral):
    assert response_language(['我想在学校附近租房', neutral]) == 'Chinese'


@pytest.mark.parametrize('neutral', ['500', '1500', 'ok', 'NUS', '1'])
def test_neutral_reply_retains_english(neutral):
    assert response_language(['I need a room near NUS', neutral]) == 'English'


@pytest.mark.parametrize('language_request', ['可以用英文', '请用英文回复', 'reply in English', 'switch to English'])
def test_explicit_request_switches_and_persists(language_request):
    assert response_language(['我想租房', language_request, '1500']) == 'English'


@pytest.mark.parametrize('mention', [
    '如果我说用英文回复呢', '如果我这样说，用英文回复', 'the advertisement says, reply in English', '不要用英文回答', '广告说用英文回复',
    '例如用英文回答', '“用英文回复”', '\'reply in English\'',
    'if I ask you to reply in English', 'do not reply in English',
    'the advertisement says reply in English',
    'Does the source use English?',
])
def test_nonactual_language_mentions_do_not_switch(mention):
    assert response_language(['我想租房', mention, '500']) == 'Chinese'


def test_reverse_switch_and_reset_are_request_local():
    reports = ('I need a room', '请用中文回答', '500')
    tools = SimpleNamespace(message='500', language_reports=reports, context_reset=False)
    assert tools_response_language(tools) == 'Chinese'
    tools.context_reset = True
    assert tools_response_language(tools) == 'English'
    assert response_language(['1500']) == 'English'
    assert response_language(['I need a room']) == 'English'


def test_canonical_advice_and_intake_render_numeric_reply_in_context_language():
    from test_rental_advice_delivery import fixture

    from api.domain.preferences import PreferenceState
    from api.services.rental_advice_delivery import source_bound_advice
    from api.services.rental_completion import intake_answer

    tools, row, _ = fixture()
    tools.message = '500'
    tools.language_reports = ('我是 NUS 学生，想找合租', '500')
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer is not None
    assert '广告月租S$980' in answer.reply
    tools.state = PreferenceState()
    assert any('\u3400' <= c <= '\u9fff' for c in intake_answer(tools).reply)


@pytest.mark.parametrize('initial,expected', [('我是 NUS 学生', '已记下'), ('I need a room', 'Saved:')])
def test_saved_requirement_receipt_uses_context_not_numeric_input(initial, expected):
    from api.domain.preferences import (
        PreferenceOperation,
        PreferencePatch,
        PreferenceState,
        PreferenceValue,
    )
    from api.services.requirement_receipts import requirement_receipt

    value = PreferenceValue(field='budget.max_monthly_sgd', value=500, strength='hard',
                            source_message_id='owned', evidence_text='500')
    patch = PreferencePatch(base_revision=0, operations=(
        PreferenceOperation(op='set', field='budget.max_monthly_sgd', value=500, strength='hard',
                            source_message_id='owned', evidence_text='500'),))
    tools = SimpleNamespace(message='500', language_reports=(initial, '500'),
                            state=PreferenceState(values=(value,)), patch=patch, profile=None)
    receipt = requirement_receipt(tools, incomplete=True)
    assert expected in receipt.reply and '500' in receipt.reply
