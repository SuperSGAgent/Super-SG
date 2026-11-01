"""Current accepted campus/address relation; never infer an endpoint from notes."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_destination_policy_reuse import CASES, recorded_provider
from test_rental_constraint_fidelity import preference

from api.domain.preferences import PreferenceState
from api.services.dynamic_places import DestinationPlaceLookup
from api.services.rental_destination_address import (
    CurrentDestinationAddressLookup,
    address_reference_disclosure,
    current_destination_address,
)

ORIGINAL = json.loads((Path(__file__).parent/'fixtures/current_campus_address_original.json').read_text())


def subject(message=None, **changes):
    mid = 'current-message'
    prior = preference('destination.school', ORIGINAL['prior_school'])
    current = preference('destination.school', ORIGINAL['canonical']).model_copy(update={
        'source_message_id': mid, 'evidence_text': '我确认是 Lakeside 校区'})
    tools = SimpleNamespace(task_protocol='rental-task-context-v2', user_id='owner', task_id='task',
        message_id=mid, context_epoch_start_turn=0, context_reset=False,
        message=message or ORIGINAL['message'], original=PreferenceState(revision=1, values=(prior,)),
        state=PreferenceState(revision=1, values=(current,)),
        task_state=SimpleNamespace(owner_id='owner', task_id='task', message_id=mid, epoch=0,
            search_paused=False, nodes=(SimpleNamespace(tool='preferences.propose', status='succeeded'),)))
    for key, value in changes.items():
        setattr(tools, key, value)
    return tools


def test_original_current_user_campus_address_relation_preserves_all_contiguous_postal_text():
    tools = subject()
    proof = current_destination_address(tools, ORIGINAL['canonical'])
    assert proof is not None
    assert proof.address == '7 Jurong West Street 41，邮编649414'
    assert tools.message[slice(*proof.address_span)] == proof.address
    assert tools.message[slice(*proof.campus_span)] == proof.campus_quote
    assert proof.canonical == ORIGINAL['canonical']


@pytest.mark.parametrize('message', [
    '假设'+ORIGINAL['message'], '以前'+ORIGINAL['message'], '广告说：'+ORIGINAL['message'],
    '朋友说：'+ORIGINAL['message'], '“'+ORIGINAL['message']+'”',
    ORIGINAL['message'].replace('，地址是', '。我朋友的地址是'),
    ORIGINAL['message'].replace('，地址是', '。房源地址是'),
    ORIGINAL['message'].replace('邮编649414', '邮编649414或649415'),
    ORIGINAL['message'].replace('我确认是 Lakeside 校区', '我不确认是 Lakeside 校区'),
    ORIGINAL['message']+'上述情况只是一个假设。',
])
def test_unowned_historical_source_uncertain_and_multiple_addresses_never_bind(message):
    assert current_destination_address(subject(message), ORIGINAL['canonical']) is None


@pytest.mark.parametrize('damage', ['owner', 'task', 'epoch', 'message', 'stale_value', 'uncommitted', 'multiple', 'notes_only'])
def test_binding_requires_owned_actual_accepted_current_same_field_refinement(damage):
    tools = subject()
    if damage in {'owner', 'task', 'epoch', 'message'}:
        setattr(tools.task_state, {'owner':'owner_id','task':'task_id','epoch':'epoch','message':'message_id'}[damage], 'foreign')
    elif damage == 'stale_value':
        tools.state = tools.state.model_copy(update={'values': (tools.state.values[0].model_copy(update={'source_message_id':'old'}),)})
    elif damage == 'uncommitted':
        tools.task_state.nodes = ()
    elif damage == 'multiple':
        tools.state = tools.state.model_copy(update={'values': (*tools.state.values, preference('destination.workplace', 'NUS'))})
    elif damage == 'notes_only':
        tools.state = tools.original
    assert current_destination_address(tools, ORIGINAL['canonical']) is None


@pytest.mark.parametrize('provider_name,scope', [
    ('CANADIAN INTERNATIONAL SCHOOL (LAKESIDE CAMPUS)', 'campus_and_address'),
    ('CANADIAN INTERNATIONAL SCHOOL', 'institution_and_address'),
    ('CANADIAN INTERNATIONAL SCHOOL (TANJONG KATONG CAMPUS)', None),
    ('OTHER INTERNATIONAL SCHOOL', None),
])
def test_exact_address_still_needs_provider_institution_not_a_guessed_campus(provider_name, scope):
    binding = current_destination_address(subject(), ORIGINAL['canonical'])
    original_provider, calls = recorded_provider(CASES[1])
    def resolve(query):
        result = original_provider.resolve(query)
        return result.model_copy(update={'candidates': [result.candidates[0].model_copy(update={'building': provider_name})]})
    lookup = CurrentDestinationAddressLookup(DestinationPlaceLookup(SimpleNamespace(resolve=resolve)), binding)
    result = lookup.resolve(binding.canonical)
    assert lookup.identity_scope == scope
    assert result.query_text == binding.canonical
    assert (result.latitude is not None) is (scope is not None)
    assert calls == ['649414']
    if scope == 'institution_and_address':
        assert '标签来自用户' in address_reference_disclosure(binding, scope)
        assert '未独立核实' in address_reference_disclosure(binding, scope)


@pytest.mark.parametrize('tail', ['，这是我朋友的地址。', '。那是我同事的地址。', '。这不是我的地址。', '。这是旧地址。'])
def test_postposed_address_attribution_cannot_bind_a_foreign_endpoint(tail):
    message = ORIGINAL['message'].split('。')[0]+tail
    assert current_destination_address(subject(message), ORIGINAL['canonical']) is None


@pytest.mark.parametrize('damage', ['ambiguous', 'multiple', 'wrong_street', 'wrong_postal'])
def test_provider_reference_requires_unique_matching_address_and_postal_before_institution(damage):
    binding = current_destination_address(subject(), ORIGINAL['canonical'])
    from api.enrichment.domain import AddressResolution
    result = AddressResolution.model_validate(CASES[1]['expected'])
    candidate = result.candidates[0]
    if damage == 'ambiguous':
        result = result.model_copy(update={'ambiguous': True})
    elif damage == 'multiple':
        result = result.model_copy(update={'candidates': [candidate, candidate]})
    elif damage == 'wrong_street':
        result = result.model_copy(update={'candidates': [candidate.model_copy(update={'road': 'OTHER ROAD'})]})
    elif damage == 'wrong_postal':
        result = result.model_copy(update={'postal_code': '649415'})
    calls = []
    def resolve(query):
        calls.append(query)
        return result
    lookup = CurrentDestinationAddressLookup(DestinationPlaceLookup(SimpleNamespace(resolve=resolve)), binding)
    assert lookup.resolve(binding.canonical).latitude is None
    assert lookup.identity_scope is None and len(calls) <= 4
