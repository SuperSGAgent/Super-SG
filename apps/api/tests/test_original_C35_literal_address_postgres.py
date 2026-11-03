"""Original F2 input sequence through actual HTTP/PG; no live model/provider."""
import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_conversation_agent_postgres import postgres_engine  # noqa: F401
from test_destination_policy_reuse import CASES, recorded_provider
from test_literal_destination_evidence_span import ADDRESS, ORIGINAL
from test_original_C34_delivery_postgres import cold_and_replay, runtime, submit
from test_rental_task_lifecycle_v2_postgres import events_for, install_inventory_io
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.services import conversation_tools
from api.services.dynamic_places import OwnedPlaceLookup


def original_turn(index):
    row = ORIGINAL['turns'][index]
    return {'message': row['message'], 'proposals': [
        {'proposal': deepcopy(p['visible_arguments'])} for p in row['proposals']]}


@pytest.mark.parametrize('native', [False, True])
def test_original_literal_address_first_proposal_reaches_verified_place_search_routes_and_replay(agent, monkeypatch, native):  # noqa: F811
    runtime(agent, monkeypatch, native)
    real_lookup = OwnedPlaceLookup.resolve
    real_locality = conversation_tools.resolve_owned_locality
    rows, calls, measured = install_inventory_io(agent, monkeypatch)
    monkeypatch.setattr(OwnedPlaceLookup, 'resolve', real_lookup)
    monkeypatch.setattr(conversation_tools, 'resolve_owned_locality', real_locality)
    provider, provider_calls = recorded_provider(CASES[1])
    monkeypatch.setattr(conversation_tools, 'address_provider', lambda: SimpleNamespace(resolve=provider.resolve))
    first = submit(agent, original_turn(0))
    assert first['conversation_agent']['final_answer_valid'] and not measured and not provider_calls
    before = len(agent.calls), len(calls)
    turn = original_turn(1)
    mid = uuid4().hex
    # The unchanged original safe literal succeeds directly; no historical
    # correction is supplied as a hidden fallback or counted as another first.
    body = submit(agent, turn, first, mid=mid, proposals=turn['proposals'][:1])
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == before[0] + 1
    assert calls[before[1]:] == ['preferences.propose', 'places.lookup', 'listings.search', 'commute.compare']
    assert set(measured) == {row.listing_id for row in rows}
    assert provider_calls == ['649414']
    assert body['advisor']['candidate_ids'] and 'TASK.MODEL_INPUT_BUDGET_EXHAUSTED' not in body['conversation_agent']['errors']
    values = {item['field']: item for item in body['preference_state']['values']}
    assert values['destination.school']['value'] == ADDRESS
    assert values['destination.school']['evidence_text'] == '地址是 ' + ADDRESS
    assert values['household.occupants']['value'] == 1 and values['budget.max_monthly_sgd']['value'] == 2200
    proof = next(e.payload for e in events_for(agent, body) if e.event_type == 'agent.task_completion')
    assert proof['status'] == 'delivered' and not proof['pending_goal_obligations'], proof
    cold, _ = cold_and_replay(agent, turn, first, body, mid, (len(agent.calls), len(calls)))
    assert any(note.quote == '我确认是 Lakeside 校区' for note in cold.notes)
    assert provider_calls == ['649414']
    before = len(calls), len(measured), len(provider_calls)
    factual_turn = original_turn(2)
    # The original third draft described a FAILED previous turn and remains
    # immutable in the fixture. This post-success control uses the SAME user
    # request/goals but a separately labelled truthful public-reference draft.
    factual_turn['proposals'][0]['proposal']['reply'] = (
        '地址 7 Jurong West Street 41，邮编649414 是你提供的。地点工具已核对该地址的公开参考点；'
        '这不能独立证明 Lakeside 校区对应关系或实际入口。本轮不新搜房。')
    factual = submit(agent, factual_turn, body)
    assert factual['conversation_agent']['final_answer_valid'], factual
    packet = json.loads(agent.calls[-1]['messages'][0]['content'])
    place = packet['previous_execution_receipts']['place']
    assert place['valid_at_read'] and place['query'] == ADDRESS
    assert place['verified_address'] == CASES[1]['expected']['standardized_address']
    assert place['identity_scope'] == 'public_reference' and place['campus_label'] == 'not_established'
    assert '地点工具已核对' in factual['reply'] and '是你提供的' in factual['reply']
    assert '不能独立证明' in factual['reply'] and '没有地点工具' not in factual['reply']
    assert factual['preference_state']['values'] == body['preference_state']['values']
    assert (len(calls), len(measured), len(provider_calls)) == before
