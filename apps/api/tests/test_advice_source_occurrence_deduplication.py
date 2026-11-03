"""One source occurrence may prove several rules; render it once, not per topic."""
from copy import deepcopy

import pytest
from test_rental_advice_delivery import fixture
from test_route_work_restriction import original_f3_two_source_tools

from api.domain.preference_identity import state_identity
from api.domain.preferences import ListingFeedbackContext
from api.domain.rental_candidate_evidence import CandidateEvidence, SourceTagEvidence
from api.services.rental_advice_delivery import (
    AdvicePresentationLimit,
    is_canonical_source_advice,
    source_bound_advice,
)


@pytest.mark.parametrize('contradictory_tag', [False, True])
def test_long_shared_rule_occurrence_retains_full_source_once_without_reply_overflow(contradictory_tag):
    # A single source paragraph includes several independent restrictions, as in
    # the preserved real F3 failure. Its unrelated context is not summarised or
    # clipped: the complete original span and quote stay bound to the source.
    rules = ('租赁规定 • 禁止吸烟 • 禁止养宠物 • 禁止访客 • 禁止煮饭 '
             + 'advertisement context for publisher confirmation ' * 32).rstrip()
    tools, row, decision = fixture(quote='普通房单人900新币/月；' + rules,
                            offer_quote='普通房单人900新币/月', amount=900)
    if contradictory_tag:
        tags = (SourceTagEvidence(quote='可煮', field='normalization_metadata.source_details.tags.0'),)
        row = row.model_copy(update={'advisor_evidence': CandidateEvidence(source_tags=tags)})
        decision = decision.model_copy(update={'source_tags': tags})
        tools.decision = lambda _: decision
        tools.search_result = tools.search_result.model_copy(update={'listings': (row,)})
    before = deepcopy((tools.state, tools.observations, row))
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer is not None
    assert len(answer.reply) <= 4000
    assert answer.reply.count(rules) == 1
    assert all(term in answer.reply for term in ('禁止吸烟', '禁止养宠物', '禁止访客', '禁止煮饭'))
    if contradictory_tag:
        assert '可煮' in answer.reply and '冲突' in answer.reply
    assert is_canonical_source_advice(answer, tools)
    assert (tools.state, tools.observations, row) == before


def test_one_unique_overlong_source_is_explicitly_blocked_without_clipping_or_new_authority():
    rules = '禁止吸烟 • 禁止养宠物 • 禁止访客 • 禁止煮饭 ' + 'unchanged source context ' * 200
    tools, row, _ = fixture(quote='普通房单人900新币/月；' + rules,
                            offer_quote='普通房单人900新币/月', amount=900)
    before = deepcopy((tools.state, tools.observations, row))
    with pytest.raises(AdvicePresentationLimit, match='ANSWER.SOURCE_PRESENTATION_LIMIT'):
        source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert (tools.state, tools.observations, row) == before


def test_personal_advice_does_not_republish_a_rejected_but_price_qualified_source():
    tools, ids = original_f3_two_source_tools()
    rejected = ids[0]
    feedback = ListingFeedbackContext(revision=1, rejected_listing_ids=(rejected,))
    tools.state = tools.state.model_copy(update={'consultation': tools.state.consultation.model_copy(
        update={'listing_feedback': feedback})})
    tools.search_identity = state_identity(tools.state)
    assert source_bound_advice(tools, listing_ids=(rejected,)) is None
    # Rejection is source-specific, not a blanket ban on the remaining pool.
    remaining = source_bound_advice(tools, listing_ids=(ids[1],))
    assert remaining is not None and remaining.listing_ids == (ids[1],)
