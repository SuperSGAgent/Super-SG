"""Mixed route outcomes retain useful evidence and exact final-payload proof."""
from copy import deepcopy
from uuid import uuid4

import pytest
from test_partial_owned_and_route_closure import failed_route_tools
from test_rental_evidence_preview import measured_pool

from api.domain.preferences import PreferenceField
from api.domain.search import ListingSearchRequest
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_completion import finalize_task_turn
from api.services.rental_evidence_preview import reference_summaries
from api.services.rental_source_verification import (
    terminal_route_failure,
)


def current_measurements(tools):
    template_tools, _ = measured_pool()
    template = next(iter(template_tools.observations.values()))
    destination = next(v.value for v in tools.state.values if v.field == PreferenceField.DESTINATION_WORKPLACE)
    tools.search_request = ListingSearchRequest(destination_anchors=(destination,))
    for index, row in enumerate(tools.search_result.listings):
        handle = f'current-route-{index}'
        value = deepcopy(template)
        value.update(preference_identity=tools.search_identity,
            listing={'listing_id': str(row.listing_id)},
            destination_reference={'label': destination})
        value['binding'].update(task_id=str(tools.task_id), listing_id=str(row.listing_id),
            observation_id=str(row.observation_id), catalog_revision='catalog-current',
            preference_revision=tools.original.revision)
        tools.observations[handle] = value
        tools.sources[handle] = {'tool': 'commute.check'}
        tools.source_listing_ids[handle] = {row.listing_id}
    return tuple(reference_summaries(tools, include_over_goal=True, factual_only=True))


def test_one_failed_child_cannot_erase_other_current_usable_measurements():
    tools = failed_route_tools()
    assert current_measurements(tools)
    tools.exploration_stop_reason = 'time_budget_reserved_for_answer'
    before = deepcopy((tools.task_state, tools.observations, tools.state))
    assert terminal_route_failure(tools) is None
    assert tools.exploration_stop_reason == 'time_budget_reserved_for_answer'
    assert (tools.task_state, tools.observations, tools.state) == before
    # The observed failed child remains recorded; no retry or false success.
    assert tools.observations['failed-route']['route_observations'][0]['status'] == 'unavailable'
    assert tools.task_state.nodes[0].status == 'succeeded'


@pytest.mark.parametrize('mutation', ['state', 'task', 'catalog', 'observation', 'expiry', 'unbound'])
def test_untrusted_success_cannot_suppress_a_real_terminal_failure(mutation):
    tools = failed_route_tools()
    current_measurements(tools)
    for handle, value in tools.observations.items():
        if not handle.startswith('current-route-'):
            continue
        if mutation == 'state': value['preference_identity'] = 'foreign'
        elif mutation == 'task': value['binding']['task_id'] = str(uuid4())
        elif mutation == 'catalog': value['binding']['catalog_revision'] = 'old'
        elif mutation == 'observation': value['binding']['observation_id'] = str(uuid4())
        elif mutation == 'expiry': value['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
        else: tools.source_listing_ids[handle] = set()
    assert not tuple(reference_summaries(tools, include_over_goal=True, factual_only=True))
    assert terminal_route_failure(tools) == 'authentication_failed'


def test_full_comparison_attests_route_and_auxiliary_payload_not_just_prefix():
    from api.services.rental_advice_delivery import is_canonical_source_advice
    tools = failed_route_tools()
    decisions = {row.listing_id: tools.decision(row) for row in tools.search_result.listings}
    tools.decision = lambda row: decisions[row.listing_id]
    assert current_measurements(tools)
    first = tools.search_result.listings[0]
    # A separate, undisclosed/excluded listing shares an address. Exact full
    # canonical identity may survive the collision; arbitrary prose may not.
    duplicate = first.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4()})
    decisions[duplicate.listing_id] = decisions[first.listing_id].model_copy(update={
        'listing_id': str(duplicate.listing_id), 'observation_id': str(duplicate.observation_id),
        'eligibility': 'excluded', 'automatic_route': 'excluded_known_conflict'})
    tools.search_result = tools.search_result.model_copy(update={
        'listings': (*tools.search_result.listings, duplicate)})
    bound, _, proof = finalize_task_turn(tools)
    validate_answer(bound, tools)
    assert len(bound.listing_ids) == 2
    assert is_canonical_source_advice(bound, tools)
    assert len(bound.travel_references) == 2
    for ref in bound.travel_references:
        assert bound.reply[ref.reply_start:ref.reply_end] == ref.text
    assert bind_execution_evidence(bound, tools) == bound
    answer, _, proof = finalize_task_turn(tools)
    assert answer == bound and proof['status'] == 'partial'
    assert proof['delivery_rejection'] is None
    assert all(goal['status'] != 'delivered' for goal in proof['goals'])
    for changed in [bound.model_copy(update={'reply': bound.reply + '\n' + first.address + '可以直接选。'}),
                    bound.model_copy(update={'listing_ids': (duplicate.listing_id,)}),
                    bound.model_copy(update={'citations': ()})]:
        assert not is_canonical_source_advice(changed, tools)
        with pytest.raises(ValueError):
            validate_answer(changed, tools)


@pytest.mark.parametrize('chinese', [False, True])
def test_unlinked_price_is_unknown_not_proof_of_a_different_party(chinese):
    from test_continued_comparison_goal import pending_fixture

    from api.services.rental_advice_delivery import source_advice_projection
    tools, row, other = pending_fixture()
    tools.message = ('条件不变，继续比较，未知项直接说。' if chinese else
        'Please continue comparing the rooms; state what is unknown.')
    # The failure's normalized amount had no source-local monthly/party offer.
    # That broad issue code is not proof that another party's quote was read.
    other = other.model_copy(update={'description': '普通房详情请询问。'})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row, other)})
    tools.observations['ads']['listings'][-1]['description'] = other.description
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    validate_answer(bind_execution_evidence(answer, tools), tools)
    assert '已读报价对应其他入住人数' not in answer.reply
    assert 'The read quote is for a different party size' not in answer.reply
    assert ('月租' in answer.reply and '待核实' in answer.reply) if chinese else 'unverified' in answer.reply
    assert other.listing_id not in answer.listing_ids and len(answer.travel_references) == 2


@pytest.mark.parametrize('chinese', [False, True])
def test_completed_route_attempts_do_not_hide_the_pending_price_or_stop_reason(chinese):
    from api.services.candidate_pool import ComparisonDeliveryStatus
    from api.services.rental_advice_comparison import _coverage_text
    status = ComparisonDeliveryStatus(status='partial', checked_count=4, requested_count=4,
        reason='priority_tradeoff_unresolved', execution_stop_reason='time_budget_reserved_for_answer',
        missing_evidence=('nearer_measured_offer_price_or_tradeoff',))
    text = _coverage_text(status, chinese=chinese)
    assert ('较近' in text and '月租' in text and '剩余时间' in text) if chinese else (
        'nearer' in text and 'price' in text and 'remaining time' in text)
    assert '只完成4' not in text and 'Only 4/4' not in text
    assert status.status == 'partial' and status.missing_evidence == ('nearer_measured_offer_price_or_tradeoff',)
