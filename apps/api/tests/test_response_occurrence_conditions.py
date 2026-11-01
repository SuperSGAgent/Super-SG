"""Current communication cannot borrow conditional or denied occurrences."""
import pytest

from api.domain.rental_followthrough import (
    current_response_occurrence,
    valid_response_request_quote,
)
from api.domain.rental_progressive import (
    RentalTaskContextV2,
    RentalTaskState,
    bind_task_proposal_v2,
)


def factual(quote, occurrence=None):
    return {'version': 'rental-task-context-v2', 'goals': [{
        'kind': 'factual', 'actor': 'current_user', 'modality': 'request',
        'quote': quote, **({'occurrence': occurrence} if occurrence else {}),
    }]}


@pytest.mark.parametrize('message,quote', [
    ('如果房源允许炒菜，就详细解释为什么选择它。', '解释为什么选择它'),
    ('If the room allows cooking, clearly explain why it fits.', 'explain why it fits'),
    ('如果预算1800，就搜索并告诉我什么房源合适。', '告诉我什么房源合适'),
    ('If my budget is 1800, recommend options and explain why they fit.', 'explain why they fit'),
    ('不要再详细解释为什么选择它。', '解释为什么选择它'),
    ('Please do not briefly explain what fits.', 'explain what fits'),
])
@pytest.mark.parametrize('full', [False, True])
def test_conditional_and_denied_speech_cannot_bind_or_reaccept_as_current(message, quote, full):
    quote = message if full else quote
    start = message.index(quote)
    span = (start, start + len(quote))
    assert not valid_response_request_quote(quote, message, span=span)
    assert current_response_occurrence(message, quote, span) is None
    with pytest.raises(ValueError):
        bind_task_proposal_v2(factual(quote), message=message)

    # Historical canonical DTOs remain readable; their old admission is not
    # permission to reaccept the same purpose under current provenance rules.
    old = RentalTaskContextV2.model_validate({'version': 'rental-task-context-v2',
        'goals': [{**factual(quote)['goals'][0], 'span': span}]})
    payload = old.model_dump_json()
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id='task', run_id='run', message_id='msg', epoch=0, base_revision=3,
        search_paused=True)
    before = state.model_dump_json()
    with pytest.raises(ValueError):
        state.accept_purpose(old, message=message, owned_ids=(),
            owned_context={k: getattr(state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')})
    assert state.model_dump_json() == before
    assert old.model_dump_json() == payload


@pytest.mark.parametrize('message', [
    '如果预算1800，会有什么不同？',
    'If my budget were 1800, what would change?',
    '如果资料不足，就详细解释缺什么。',
    'If evidence is incomplete, clearly explain what is missing.',
    '如果你方便，请解释为什么。',
    'If you can, please explain why.',
    '请解释“不要做饭”是什么意思？',
    'What does "do not cook" mean in this ad?',
])
def test_current_consultation_keeps_pause_and_has_no_execution_authority(message):
    context = bind_task_proposal_v2(factual(message), message=message)
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id='task', run_id='run', message_id='msg', epoch=0, base_revision=3,
        search_paused=True)
    accepted = state.accept_purpose(context, message=message, owned_ids=(),
        owned_context={k: getattr(state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')})
    assert accepted.search_paused and not accepted.nodes and not accepted.proposed_actions


@pytest.mark.parametrize('message,quote', [
    ('不要解释为什么。请解释为什么。', '解释为什么'),
    ('如果房源允许炒菜，就解释为什么。请解释为什么。', '解释为什么'),
    ('“如果资料不足，就解释缺什么。”如果资料不足，就解释缺什么。', '如果资料不足，就解释缺什么。'),
    ('"Please explain why." Please explain why.', 'Please explain why.'),
])
def test_identical_words_cannot_borrow_a_different_current_occurrence(message, quote):
    first = message.index(quote)
    last = message.rindex(quote)
    assert first != last
    for start, expected in [(first, False), (last, True)]:
        span = (start, start + len(quote))
        assert valid_response_request_quote(quote, message, span=span) is expected
        assert (current_response_occurrence(message, quote, span) is not None) is expected
