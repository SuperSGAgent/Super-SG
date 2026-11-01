"""Actual evidence binding/unchanged grounding for missing measured summaries."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_rental_constraint_fidelity import preference
from test_rental_evidence_preview import measured_pool

from api.commute.answer_contracts import TravelReference
from api.domain.conversation_agent import AgentStep
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.search import ListingSearchRequest
from api.services.conversation_agent import bind_execution_evidence, validate_answer


def active_pool():
    tools, rows = measured_pool()
    tools.state = tools.original = PreferenceState(values=(*tools.state.values,
        preference('destination.school', 'NTU')))
    tools.search_identity = state_identity(tools.state)
    tools.search_request = ListingSearchRequest(destination_anchors=('NTU',))
    tools.search_locality = SimpleNamespace(reference_address='NTU Administration Building')
    tools.search_is_partial = False
    tools.message = '其他条件不变，继续比较房间'
    for observation in tools.observations.values():
        observation['preference_identity'] = tools.search_identity
    return tools, rows


def answer(rows):
    return AgentStep(action='answer', intent='preview', reply='广告的租金口径、做饭和空房仍需核实。',
        listing_ids=tuple(row.listing_id for row in rows))


def test_missing_current_measurements_delivered_without_state_selection_or_model_changes():
    tools, rows = active_pool()
    original = answer(rows)
    before = deepcopy(tools.__dict__)
    bound = bind_execution_evidence(original, tools)
    validate_answer(bound, tools)
    assert bound.reply.startswith(original.reply)
    assert bound.listing_ids == original.listing_ids and bound.intent == original.intent
    assert bound.reply.count('大概28分钟') == 2
    assert 'Boon Lay MRT' in bound.reply and 'NTU' in bound.reply and '08:30' in bound.reply
    assert '接驳未计入' in bound.reply and '完整比较尚未完成' not in bound.reply
    assert len(bound.route_plans) == 2 and len(bound.travel_references) == 2
    for ref in bound.travel_references:
        assert bound.reply[ref.reply_start:ref.reply_end] == ref.text
    assert tools.state == before['state'] and tools.observations == before['observations']
    assert bind_execution_evidence(bound, tools) == bound


@pytest.mark.parametrize('scope', ['pause', 'prior_pause', 'source', 'browse', 'hypothetical', 'no_search', 'no_destination', 'intake'])
def test_nonpersonalized_or_controlled_work_never_gets_a_commute_append(scope):
    tools, rows = active_pool()
    paused = False
    if scope == 'pause': tools.message = '暂停找房'
    elif scope == 'prior_pause': paused = True
    elif scope == 'source': tools.search_is_partial = True
    elif scope == 'browse': tools.message = 'just browse'
    elif scope == 'hypothetical': tools.message = '假设我去NTU，比较会怎样？'
    elif scope == 'no_search': tools.search_request = None
    elif scope == 'no_destination':
        tools.state = PreferenceState(values=tools.state.values[:2])
    else:
        tools.state = PreferenceState(values=(preference('destination.school', 'NTU'),))
    bound = bind_execution_evidence(answer(rows), tools, search_paused=paused)
    assert bound.reply == answer(rows).reply and not bound.travel_references


@pytest.mark.parametrize('cause', ['identity', 'context', 'task', 'catalog', 'revision', 'observation',
    'expiry', 'naive_expiry', 'naive_departure', 'failed', 'unmeasured', 'scope', 'version', 'stale', 'unseen', 'unbound'])
def test_untrusted_or_outdated_evidence_is_never_appended(cause):
    tools, rows = active_pool()
    for source in tools.observations.values():
        if cause == 'identity': source['preference_identity'] = 'other'
        elif cause == 'context': source['context_identity'] = 'other'
        elif cause == 'task': source['binding']['task_id'] = str(uuid4())
        elif cause == 'catalog': source['binding']['catalog_revision'] = 'old'
        elif cause == 'revision': source['binding']['preference_revision'] += 1
        elif cause == 'observation': source['binding']['observation_id'] = str(uuid4())
        elif cause == 'expiry': source['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
        elif cause == 'naive_expiry': source['route']['expires_at'] = '2099-01-01T00:00:00'
        elif cause == 'naive_departure': source['route']['travel_at'] = '2099-01-01T08:30:00'
        elif cause == 'failed': source['status'] = 'failed'
        elif cause == 'unmeasured': source['measured_reference_route'] = False
        elif cause == 'scope': source['measurement_scope'] = 'property_doorstep'
        elif cause == 'version': source['route'].update(provider='onemap', provider_version='obsolete')
        elif cause == 'stale': source['route']['stale'] = True
    if cause == 'unseen': tools.observed_listing_ids.clear()
    if cause == 'unbound': tools.source_listing_ids.clear()
    bound = bind_execution_evidence(answer(rows), tools)
    assert bound.reply == answer(rows).reply and not bound.travel_references


def test_existing_false_travel_claim_is_rejected_not_replaced_by_correct_summary():
    tools, rows = active_pool()
    raw = answer(rows).model_copy(update={'reply': '公共交通大概999分钟。',
        'travel_references': (TravelReference(text='公共交通大概999分钟。', kind='verified_measurement',
            source='source-1', itinerary_index=0, minutes=999),)})
    with pytest.raises(ValueError, match='ROUTE_DURATION_MISMATCH'):
        bind_execution_evidence(raw, tools)
    assert raw.reply == '公共交通大概999分钟。'


def test_unselected_measurement_is_not_delivered_and_english_spans_validate():
    tools, rows = active_pool()
    tools.message = 'Please continue comparing my room requirements.'
    bound = bind_execution_evidence(answer(rows[:1]), tools)
    validate_answer(bound, tools)
    assert len(bound.travel_references) == 1
    assert bound.travel_references[0].source == 'source-1'
    assert 'about 28 minutes' in bound.reply and 'Singapore time' in bound.reply


def test_multi_plan_uses_recomputed_mean_and_does_not_duplicate_existing_plan():
    tools, rows = active_pool()
    for source in tools.observations.values():
        source['route']['itineraries'].append({'total_seconds':1800, 'walking_seconds':180, 'transfers':1, 'legs':[]})
    bound = bind_execution_evidence(answer(rows), tools)
    validate_answer(bound, tools)
    assert bound.reply.count('大概29分钟') == 2
    assert all(ref.kind == 'route_mean' for ref in bound.travel_references)
    assert bind_execution_evidence(bound, tools) == bound


def test_max_eight_ids_with_equivalent_reference_share_one_summary_and_bounded_plans():
    tools, rows = active_pool()
    template = deepcopy(tools.observations['source-1'])
    template['origin_reference']['address'] = 'Boon Lay MRT verified address'
    template['destination_reference']['address'] = 'NTU verified address'
    template['route'].update(provider='onemap', provider_version='routing-v2')
    tools.observations.clear(); tools.sources.clear(); tools.source_listing_ids.clear()
    rows[:] = [deepcopy(rows[0]) for _ in range(8)]
    for index, row in enumerate(rows):
        row.listing_id, row.observation_id = uuid4(), uuid4()
        handle = f'source-{index+1}'
        source = deepcopy(template)
        source['listing']['listing_id'] = str(row.listing_id)
        source['binding'].update(listing_id=str(row.listing_id), observation_id=str(row.observation_id))
        tools.observations[handle] = source; tools.sources[handle] = {'tool':'commute.check'}
        tools.source_listing_ids[handle] = {row.listing_id}
    tools.search_result.listings = rows
    tools.observed_listing_ids = {row.listing_id for row in rows}
    bound = bind_execution_evidence(answer(rows), tools)
    validate_answer(bound, tools)
    assert len(bound.listing_ids) == 8 and len(bound.route_plans) == 1
    assert len(bound.travel_references) == 1 and bound.reply.count('大概28分钟') == 1
    assert len(bound.citations) <= 8
    AgentStep.model_validate(bound.model_dump())


def test_full_typed_answer_cannot_overflow_reply_when_evidence_is_appended():
    tools, rows = active_pool()
    raw = answer(rows).model_copy(update={'reply': '广告' * 2000})
    with pytest.raises(ValueError):
        bind_execution_evidence(raw, tools)
    assert len(raw.reply) == 4000


def test_existing_empty_estimate_plan_gets_measurement_without_duplicate_plan():
    from api.commute.answer_contracts import RoutePlan
    tools, rows = active_pool()
    raw = answer(rows[:1]).model_copy(update={
        'route_plans': (RoutePlan(source='source-1', purpose='estimate'),)})
    bound = bind_execution_evidence(raw, tools)
    validate_answer(bound, tools)
    assert len(bound.route_plans) == 1 and len(bound.travel_references) == 1


def test_eight_distinct_references_fail_boundedly_instead_of_exceeding_three_plans():
    tools, rows = active_pool()
    for index in range(6):
        row = deepcopy(rows[0]);row.listing_id, row.observation_id = uuid4(), uuid4()
        source = deepcopy(tools.observations['source-1'])
        source['listing']['listing_id'] = str(row.listing_id)
        source['binding'].update(listing_id=str(row.listing_id), observation_id=str(row.observation_id))
        source['origin_reference']['label'] = f'Independent origin {index}'
        handle = f'extra-{index}'
        tools.observations[handle] = source;tools.sources[handle] = {'tool':'commute.check'}
        tools.source_listing_ids[handle] = {row.listing_id};tools.observed_listing_ids.add(row.listing_id)
        rows.append(row)
    tools.search_result.listings = rows
    with pytest.raises(ValueError, match='TOO_MANY_ROUTE_PLANS'):
        bind_execution_evidence(answer(rows), tools)
