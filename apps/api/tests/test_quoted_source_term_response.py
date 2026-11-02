"""An outer term question is not adoption of an advertisement's instructions."""
import pytest

from api.domain.rental_followthrough import current_response_occurrence
from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.domain.rental_selection import current_user_request_occurrence

ORIGINAL = '租房广告里写“每月”是在说明付款周期吗？只解释词义，不替我找房。'
ORIGINAL_QUOTE = '租房广告里写“每月”是在说明付款周期吗'


def factual(quote):
    return {'version': 'rental-task-context-v2', 'control': 'unchanged', 'goals': [{
        'kind': 'factual', 'actor': 'current_user', 'modality': 'request', 'quote': quote}]}


@pytest.mark.parametrize('message,quote', [
    (ORIGINAL, ORIGINAL_QUOTE),
    ('广告里写“不要付押金”是什么意思？', '广告里写“不要付押金”是什么意思'),
    ('广告写：“按月”是指每月付款吗？', '广告写：“按月”是指每月付款吗'),
    ('房东说“月租”是指租金而非押金吗？', '房东说“月租”是指租金而非押金吗'),
    ('合同里写“押金”是什么意思？', '合同里写“押金”是什么意思'),
    ('请解释租房广告中“每月”的意思。', '请解释租房广告中“每月”的意思。'),
    ('不要找房。广告里写“每月”是什么意思？', '广告里写“每月”是什么意思'),
    ('广告写“每月”的意思是什么？', '广告写“每月”的意思是什么'),
    ('假如广告写“每月”是指按月付款吗？', '假如广告写“每月”是指按月付款吗'),
    ('我现在问：举个例子：广告写“每月”是什么意思？', '我现在问：举个例子：广告写“每月”是什么意思'),
    ('广告写“每月”是否表示每个月付一次？', '广告写“每月”是否表示每个月付一次？'),
    ('广告写“每月”是不是按月付款？', '广告写“每月”是不是按月付款？'),
    ('广告写“每月”是否表示每个月付一次？', '广告写“每月”是否表示每个月付一次'),
    ('广告写“每月”是不是按月付款？', '广告写“每月”是不是按月付款'),
])
def test_owned_outer_term_question_is_communication_only(message, quote):
    start = message.index(quote)
    span = (start, start + len(quote))
    proof = current_response_occurrence(message, quote, span)
    assert proof is not None and proof.authority == 'current_communication_only'
    bound = bind_task_proposal_v2(factual(quote), message=message)
    assert bound.goals[0].span == span and bound.control == 'unchanged'
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id='task', run_id='run', message_id='msg', epoch=0, base_revision=3,
        search_paused=True)
    accepted = state.accept_purpose(bound, message=message, owned_ids=(),
        owned_context={k: getattr(state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')})
    assert accepted.search_paused and not accepted.nodes and not accepted.proposed_actions
    assert accepted.base_revision == state.base_revision


@pytest.mark.parametrize('message,quote', [
    ('广告里写“每月是什么意思？”', '广告里写“每月是什么意思？”'),
    ('广告里写“请解释每月的意思。”', '请解释每月的意思。'),
    ('广告写：请解释押金是什么意思？', '请解释押金是什么意思'),
    ('朋友说广告里写“每月”是什么意思？', '广告里写“每月”是什么意思'),
    ('这只是例句：请解释租房广告中“每月”的意思。', '请解释租房广告中“每月”的意思。'),
    ('这只是例句：广告里写“每月”是什么意思？', '广告里写“每月”是什么意思'),
    ('不要解释“每月”的意思。', '解释“每月”的意思'),
    ('不要问广告里写“每月”是什么意思。', '广告里写“每月”是什么意思'),
    ('广告里写“每月”是什么意思？', '广告里写“每月”'),
    ('广告里写“每月”是在说明付款周期。', '广告里写“每月”是在说明付款周期'),
    ('广告里写“每月是在说明付款周期吗？', '广告里写“每月是在说明付款周期吗'),
    ('房东问“每月”是什么意思？', '房东问“每月”是什么意思？'),
    ('朋友问“押金”是什么意思？', '朋友问“押金”是什么意思？'),
    ('我以前问过“每月”是什么意思？', '我以前问过“每月”是什么意思？'),
    ('He asked “deposit”是什么意思？', 'He asked “deposit”是什么意思？'),
    ('广告里写“月租“每月”是什么意思？”', '广告里写“月租“每月”是什么意思'),
    ('朋友说“每月”是他不知道什么意思的词。', '朋友说“每月”是他不知道什么意思的词。'),
    ('朋友说“每月”是他问过是什么意思。', '朋友说“每月”是他问过是什么意思。'),
    ('举个例子：房东说“押金”是什么意思？', '举个例子：房东说“押金”是什么意思？'),
    ('举个例子：广告写“每月”是什么意思？', '举个例子：广告写“每月”是什么意思？'),
    ('比如，广告写“每月”是什么意思？', '比如，广告写“每月”是什么意思？'),
    ('朋友说“每月”是他不知道什么意思的词？', '朋友说“每月”是他不知道什么意思的词？'),
    ('朋友说“每月”是否按月付款他不知道。', '朋友说“每月”是否按月付款他不知道。'),
    ('广告写“每月”是不是按月付款他没说明。', '广告写“每月”是不是按月付款他没说明。'),
    ('朋友说“每月”是否按月付款他不知道。什么意思？', '朋友说“每月”是否按月付款他不知道。'),
    ('广告写“每月？”是不是按月付款他没说明。', '广告写“每月？”是不是按月付款他没说明。'),
    ('广告写“每月”是否表示每个月付一次。', '广告写“每月”是否表示每个月付一次'),
    ('广告写“每月”是不是按月付款。', '广告写“每月”是不是按月付款'),
])
def test_reported_denied_clipped_and_nonquestion_do_not_borrow_outer_request(message, quote):
    start = message.index(quote)
    assert current_response_occurrence(message, quote, (start, start + len(quote))) is None
    with pytest.raises(ValueError):
        bind_task_proposal_v2(factual(quote), message=message)


def test_original_outer_question_does_not_become_personal_execution():
    assert not current_user_request_occurrence(ORIGINAL, ORIGINAL_QUOTE,
        (0, len(ORIGINAL_QUOTE)), personal_execution=True)
