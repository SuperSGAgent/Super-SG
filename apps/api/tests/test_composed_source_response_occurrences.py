"""Quote grouping must not change original communication or source authority."""
import re

import pytest
from test_conditional_source_content_response import ORIGINAL

from api.domain.rental_followthrough import (
    current_response_occurrence,
    valid_response_request_quote,
)
from api.domain.rental_progressive import (
    TaskProposalBindingError,
    bind_task_proposal_v2,
)
from api.domain.rental_selection import current_user_request_occurrence

MERGED = ORIGINAL[7:63]
CAPTURED_SOURCE_ID = 'f7787455-f1e6-4937-aba6-3b6f68f34f5e'


def test_complete_actual_merged_proposal_proves_origin_not_identifier_authority():
    bound = bind_task_proposal_v2({'version': 'rental-task-context-v2', 'control': 'unchanged',
        'goals': [{'kind': 'source_inspection', 'actor': 'current_user', 'modality': 'request',
            'quote': MERGED, 'listing_ids': [CAPTURED_SOURCE_ID], 'original_text': True}]}, message=ORIGINAL)
    assert bound.goals[0].span == (7, 63)
    # Origin binding must not silently fix the captured model's source ID.
    # The independently owned current selector still gates that ID downstream.
    assert bound.goals[0].listing_ids == (CAPTURED_SOURCE_ID,)
    assert bound.control == 'unchanged'


def test_actual_whole_and_constituents_keep_same_communication_only_proof():
    for quote in (ORIGINAL[7:29], ORIGINAL[29:63], MERGED):
        start = ORIGINAL.index(quote)
        proof = current_response_occurrence(ORIGINAL, quote, (start, start + len(quote)))
        assert proof is not None and proof.authority == 'current_communication_only'
    assert not current_user_request_occurrence(ORIGINAL, MERGED, (7, 63))


@pytest.mark.parametrize('message', [
    '请解释已有广告。请说明未知费用。',
    'What does this ad state? If the evidence is incomplete, explain what remains unknown.',
])
def test_independently_current_adjacent_response_acts_can_compose(message):
    assert current_response_occurrence(message, message, (0, len(message))) is not None


@pytest.mark.parametrize('message', [
    '预算500。请解释已有广告。',
    '预算500然后解释已有广告。请说明未知费用。',
    '如果预算1800，请说明原因。请解释已有广告。',
    '如果两个人入住，请说明原因。请解释已有广告。',
    '如果允许做饭，请说明原因。请解释已有广告。',
    '请解释已有广告。以后请说明未知费用。',
    '请解释已有广告。不要说明未知费用。',
    '请解释已有广告。“请说明未知费用。”',
    '请解释已有广告。朋友说：请说明未知费用。',
    '请解释已有广告。请说明未知费用，这是朋友说的。',
    'My budget is 500 then explain the reasons. Please clarify unknown fees.',
    'Please explain the ad. Do not clarify unknown fees.',
])
def test_no_uncovered_declaration_denial_foreign_or_world_segment_is_promoted(message):
    # The composed response-act proof must cover the whole quote. The separate
    # ordinary current-speaker path can legitimately carry factual statements;
    # that existing contract is not replaced by this communication projection.
    assert not valid_response_request_quote(message, message, span=(0, len(message)))


def test_conditional_antecedent_cannot_borrow_the_unquoted_response_consequent():
    quote = ORIGINAL[7:43]  # Own question plus only the next conditional premise.
    assert current_response_occurrence(ORIGINAL, quote, (7, 43)) is None


def test_repeated_whole_quote_cannot_borrow_a_positive_occurrence():
    message = ORIGINAL + '广告写：“' + MERGED + '”。'
    matches = list(re.finditer(re.escape(MERGED), message))
    assert len(matches) == 2
    assert current_response_occurrence(message, MERGED, matches[0].span()) is not None
    assert current_response_occurrence(message, MERGED, matches[1].span()) is None


@pytest.mark.parametrize('kind', ['needs', 'personal_comparison', 'owned_comparison', 'source_browse'])
def test_composed_response_cannot_authorize_other_goal_kinds(kind):
    goal = {'kind': kind, 'actor': 'current_user', 'modality': 'request', 'quote': MERGED}
    if kind == 'owned_comparison':
        goal['listing_ids'] = [CAPTURED_SOURCE_ID]
    with pytest.raises(TaskProposalBindingError, match='TASK.PURPOSE_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2({'version': 'rental-task-context-v2', 'control': 'unchanged',
            'goals': [goal]}, message=ORIGINAL)


def test_quantitative_source_question_uses_existing_single_owned_selector():
    from test_original_source_selector_frame import case
    from test_task_purpose_v2_binding import proposal

    from api.services.rental_task_lifecycle import reconcile_goal_scope

    tools, ids, _ = case()
    tools.message = '它的押金多少？'
    tools.historical_listing_ids = {ids[0]}
    tools.source_consultation_refs = tools.source_consultation_refs[:1]
    purpose = bind_task_proposal_v2(proposal(tools.message, 'source_inspection',
        listing_ids=[str(ids[0])], original_text=True), message=tools.message)
    accepted, allowed = reconcile_goal_scope(tools, purpose)
    assert allowed == {str(ids[0])}
    assert accepted.goals[0].listing_ids == (str(ids[0]),)
    assert tools.task_state.search_paused and not tools.task_state.nodes


@pytest.mark.parametrize('message,quote', [
    ('不要问押金多少', '押金多少'),
    ('不想问押金多少', '押金多少'),
    ('广告写押金多少', '押金多少'),
    ('朋友问押金多少', '押金多少'),
    ('如果预算1800，就告诉我押金多少', '押金多少'),
    ('以前问过押金多少', '押金多少'),
    ('押金多少只是一个假设', '押金多少'),
    ('报价500然后问多少', '报价500然后问多少'),
])
def test_quantitative_question_keeps_original_request_provenance(message, quote):
    found = re.search(re.escape(quote), message)
    assert not valid_response_request_quote(quote, message, span=found.span())


@pytest.mark.parametrize('message', [
    '以前那套广告的押金多少？',
    '我现在问：它的押金多少？',
    '朋友问过别的问题，我现在问：它的押金多少？',
    '请解释为什么不想做饭会影响入住。',
])
def test_current_question_is_not_its_past_topic_or_negated_business_proposition(message):
    quote = message.split('，')[-1] if '，' in message else message
    start = message.index(quote)
    assert valid_response_request_quote(quote, message, span=(start, start + len(quote)))


def test_quantitative_repeated_question_cannot_borrow_earlier_positive_occurrence():
    message = '它的押金多少？不要问它的押金多少。'
    quote = '它的押金多少'
    first, second = list(re.finditer(re.escape(quote), message))
    assert valid_response_request_quote(quote, message, span=first.span())
    assert not valid_response_request_quote(quote, message, span=second.span())
