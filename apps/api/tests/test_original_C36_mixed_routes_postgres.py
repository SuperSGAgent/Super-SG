"""Original three messages, mixed nearer-unpriced routes, real HTTP/PG lifecycle."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import postgres_engine  # noqa: F401
from test_destination_policy_reuse import CASES, recorded_provider
from test_literal_destination_evidence_span import ADDRESS
from test_original_C34_delivery_postgres import cold_and_replay, runtime, submit
from test_original_C35_literal_address_postgres import original_turn
from test_rental_advice_delivery import fixture
from test_rental_task_lifecycle_v2_postgres import events_for, install_inventory_io
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.commute.comparison import compare_itineraries
from api.domain.preference_identity import state_identity
from api.domain.rental_decision import decision_evidence
from api.services import conversation_commutes, conversation_tools
from api.services.dynamic_places import OwnedPlaceLookup
from api.services.search import _projection_metadata


def mixed_inventory(agent, monkeypatch):  # noqa: F811
    seed, calls, measured = install_inventory_io(agent, monkeypatch)
    prior, _, _ = fixture()
    rows = tuple(seed[0].model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'title': label, 'address': label, 'diversity_group': label,
        'description': ('普通房详情请询问。' if index < 2 else '普通房，单人900/月。'),
        'monthly_rent_sgd': Decimal(450 if index < 2 else 900)})
        for index, label in enumerate(('Near One', 'Near Two', 'Failed Third', 'Priced Farther')))
    def search(session, request, **kwargs):
        projection = _projection_metadata(session)
        context = kwargs['assessment_context']
        current = tuple(row.model_copy(update={'candidate_assessment': decision_evidence(row,
            context.state, reports=context.reports, owner_id=context.owner_id,
            task_id=context.task_id, context_epoch=context.context_epoch,
            catalog_revision=projection.catalog_revision)}) for row in rows)
        for row in current[:2]:
            assert {c.topic for c in row.candidate_assessment.conditions if c.outcome != 'pass'} == {
                'party_monthly_price'}, row.candidate_assessment.model_dump(mode='json')
        return inventory(*current).model_copy(update={'projection': projection})
    def measure(*args, **kwargs):
        key = kwargs['listing_id']
        measured.append(key)
        index = next(i for i, row in enumerate(rows) if row.listing_id == key)
        row = rows[index]
        value = deepcopy(prior.observations['route'])
        value.pop('tool')
        value['listing'] = {'listing_id': str(key), 'observation_id': str(row.observation_id)}
        value['preference_identity'] = state_identity(kwargs['validated_state'])
        value['binding'].update(task_id=str(agent.task), catalog_revision=kwargs['catalog_fence'],
            listing_id=str(key), observation_id=str(row.observation_id),
            preference_revision=kwargs['preference_revision'])
        value['destination_reference'] = {'label': ADDRESS}
        if index == 2:
            value.update(status='unavailable', reason='ROUTE.NO_USABLE_ITINERARY', measured_reference_route=False)
        else:
            value['origin_reference'] = {'label': ('Jurong East MRT', 'Boon Lay MRT', '', 'Jalan Besar MRT')[index]}
            value['route']['itineraries'][0]['total_seconds'] = (15, 16, 0, 54)[index] * 60
            # The real provider includes this computed aggregate; the compare
            # tool derives its read-view minutes from it, not an arbitrary mock
            # top-level number. Keep both projections tied to the itineraries.
            value['route']['comparison'] = compare_itineraries(value['route']['itineraries'])
        return value
    monkeypatch.setattr(conversation_tools, 'search_listings', search)
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measure)
    return rows, calls, measured


@pytest.mark.parametrize('native', [False, True])
def test_original_C36_three_turns_deliver_measured_near_unknown_price_without_false_completion(agent, monkeypatch, native):  # noqa: F811
    runtime(agent, monkeypatch, native)
    real_lookup, real_locality = OwnedPlaceLookup.resolve, conversation_tools.resolve_owned_locality
    rows, calls, measured = mixed_inventory(agent, monkeypatch)
    monkeypatch.setattr(OwnedPlaceLookup, 'resolve', real_lookup)
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', real_locality)
    provider, provider_calls = recorded_provider(CASES[1])
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: SimpleNamespace(resolve=provider.resolve))
    first = submit(agent, original_turn(0))
    before = len(calls), len(agent.calls)
    turn, mid = original_turn(1), uuid4().hex
    body = submit(agent, turn, first, mid=mid, proposals=turn['proposals'][:1])
    assert len(agent.calls) == before[1] + 1
    assert calls[before[0]:] == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare']
    assert set(measured) == {row.listing_id for row in rows} and provider_calls == ['649414']
    assert body['advisor']['candidate_ids'] == [str(rows[3].listing_id)]
    assert all(name in body['reply'] for name in ('Near One', 'Near Two', 'Priced Farther'))
    assert all(text in body['reply'] for text in ('15分钟', '16分钟', '54分钟', '月租口径仍待核实'))
    assert '路线尝试没有取得可用结果' not in body['reply']
    assert '已读报价对应其他入住人数' not in body['reply']
    assert 'S$450' not in body['reply']  # Normalized number is NOT a qualified party price.
    proof = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    assert proof['status'] == 'partial' and proof['delivery_rejection'] is None
    assert proof['goals'][0]['missing'] == ['nearer_measured_offer_price_or_tradeoff']
    assert body['conversation_agent']['tool_calls'] == 4
    cold_and_replay(agent, turn, first, body, mid, (len(agent.calls), len(calls)))
    assert len(calls) == before[0] + 4
    prior_counts = len(calls), len(measured), len(provider_calls)
    factual = original_turn(2)
    factual['proposals'][0]['proposal']['reply'] = (
        '地址 7 Jurong West Street 41，邮编649414 是你提供的。地点工具已核对公开参考点；'
        '尚未独立证明校区入口或所有房源均适合。本轮不新搜房。')
    last = submit(agent, factual, body)
    assert last['conversation_agent']['final_answer_valid']
    assert last['preference_state']['values'] == body['preference_state']['values']
    assert (len(calls), len(measured), len(provider_calls)) == prior_counts
