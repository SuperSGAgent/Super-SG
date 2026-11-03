"""Original observed provider facts, shared policy; no live provider access."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.enrichment.domain import AddressResolution
from api.enrichment.providers import (
    AddressProviderAuthenticationError,
    AddressProviderError,
)
from api.services.dynamic_places import (
    DestinationPlaceLookup,
    DynamicPlaceLookup,
    PlaceLookupAttemptLimit,
)
from api.services.location_references import (
    destination_reference_disclosure,
    destination_reference_name,
)

CASES = json.loads((Path(__file__).parent / 'fixtures/actual_destination_reference_provider_reads.json').read_text())['cases']


def recorded_provider(case):
    calls = []
    def resolve(query):
        calls.append(query)
        matches = [a for a in case['attempts'] if a['query'] == query]
        assert len(matches) == 1, query
        return AddressResolution.model_validate(matches[0]['result'])
    return SimpleNamespace(resolve=resolve), calls


@pytest.mark.parametrize('case', CASES, ids=lambda c: c['label'])
def test_original_three_destination_strings_reuse_existing_verified_chain(case):
    provider, calls = recorded_provider(case)
    lookup = DestinationPlaceLookup(provider)
    result = lookup.resolve(case['raw'])
    assert result.model_dump(mode='json') == case['expected']
    assert result.query_text == case['raw']
    assert calls == lookup.attempts == [a['query'] for a in case['attempts']]


@pytest.mark.parametrize('raw', ['8 Jurong West Street 41，邮编649414',
    '7 Jurong West Street 42，邮编649414', '7 Jurong West Street 41 649414 649415',
    '请帮我查 7 Jurong West Street 41，邮编649414'])
def test_postal_keeps_all_conflicting_street_and_literal_evidence(raw):
    case = CASES[1]
    good = AddressResolution.model_validate(case['attempts'][0]['result'])
    result = DestinationPlaceLookup(SimpleNamespace(resolve=lambda q: good)).resolve(raw)
    assert result.latitude is None and result.query_text == raw


@pytest.mark.parametrize('mutation', ['wrong_address', 'foreign_provider', 'no_coordinates', 'multiple_candidates', 'candidate_mismatch', 'point_mismatch'])
def test_registered_station_roundtrip_never_accepts_mismatched_or_untrusted_point(mutation):
    case = CASES[0]
    provider, calls = recorded_provider(case)
    original = provider.resolve
    def resolve(query):
        result = original(query)
        if len(calls) == 2:
            changes = {'wrong_address': {'standardized_address': 'OTHER STATION'},
                'foreign_provider': {'provider': 'untrusted'},
                'no_coordinates': {'latitude': None},
                'multiple_candidates': {'candidates': result.candidates * 2},
                'candidate_mismatch': {'candidates': [result.candidates[0].model_copy(update={'address': 'OTHER STATION'})]},
                'point_mismatch': {'latitude': result.latitude + 0.001}}[mutation]
            result = result.model_copy(update=changes)
        return result
    result = DestinationPlaceLookup(SimpleNamespace(resolve=resolve)).resolve(case['raw'])
    assert result.latitude is None


@pytest.mark.parametrize('raw', ['NUS Faculty of Arts 附近', '7 Jurong West Street 41 附近', 'Unknown College 附近'])
def test_suffix_projection_cannot_replace_precise_or_unregistered_endpoint(raw):
    assert destination_reference_name(raw) == raw
    assert destination_reference_disclosure(raw) is None


@pytest.mark.parametrize('raw', ['NUS附近', 'NUS nearby', 'Raffles Place MRT 附近', 'Jurong East MRT 周边'])
def test_registered_suffix_preserves_default_reference_disclosure(raw):
    normalized = destination_reference_name(raw)
    assert normalized != raw
    assert destination_reference_disclosure(raw) == destination_reference_disclosure(normalized)
    assert destination_reference_disclosure(raw)


def test_generic_place_question_does_not_use_destination_campus_default():
    from api.domain.campus_references import NUS_QUERY
    calls = []
    def resolve(query):
        calls.append(query)
        return AddressResolution(query_text=query, precision='unresolved', ambiguous=False)
    DynamicPlaceLookup(SimpleNamespace(resolve=resolve)).resolve('NUS附近')
    assert NUS_QUERY not in calls


def test_owned_destination_keeps_dynamic_aliases_and_retryable_failure_policy():
    from test_dynamic_places import point
    calls = []
    def resolve(query):
        calls.append(query)
        if query == 'KTPH':
            raise AddressProviderError('temporary literal failure')
        return point('KHOO TECK PUAT HOSPITAL')
    lookup = DestinationPlaceLookup(SimpleNamespace(resolve=resolve), ['Orchard MRT', 'Khoo Teck Puat Hospital'])
    result = lookup.resolve('KTPH')
    assert result.query_text == 'KTPH' and result.latitude
    assert calls == ['KTPH', 'Khoo Teck Puat Hospital']
    assert lookup.rejected_alternatives == ['Orchard MRT']


def test_authentication_failure_stops_before_alternative():
    calls = []
    def resolve(query):
        calls.append(query)
        raise AddressProviderAuthenticationError('fixture')
    lookup = DestinationPlaceLookup(SimpleNamespace(resolve=resolve), ['Khoo Teck Puat Hospital'])
    with pytest.raises(AddressProviderAuthenticationError):
        lookup.resolve('KTPH')
    assert calls == ['KTPH']


def test_actual_provider_attempt_limit_includes_nested_station_roundtrips(monkeypatch):
    from api.services.location_references import DestinationReferenceLookup
    calls = []
    def excessive(self, raw):
        for _ in range(5):
            self.provider.resolve(raw)
    monkeypatch.setattr(DestinationReferenceLookup, 'resolve', excessive)
    def resolve(query):
        calls.append(query)
        return AddressResolution(query_text=query, precision='unresolved', ambiguous=False)
    lookup = DestinationPlaceLookup(SimpleNamespace(resolve=resolve))
    with pytest.raises(PlaceLookupAttemptLimit):
        lookup.resolve('arbitrary')
    assert len(calls) == len(lookup.attempts) == 4
