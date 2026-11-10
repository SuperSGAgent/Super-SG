from types import SimpleNamespace

import pytest

from api.domain.bilingual_places import bilingual_place
from api.enrichment.domain import AddressCandidate, AddressResolution
from api.services.dynamic_places import DestinationPlaceLookup, DynamicPlaceLookup


def point(name="PEOPLE'S PARK COMPLEX", address='1 PARK ROAD SINGAPORE 059108'):
    candidate = AddressCandidate(address=address, building=name,
        latitude=1.284, longitude=103.842)
    return AddressResolution(query_text=name, standardized_address=address,
        latitude=candidate.latitude, longitude=candidate.longitude,
        precision='building', ambiguous=False, candidates=[candidate],
        provider_version='common-elastic-v2')


@pytest.mark.parametrize('factory', [DynamicPlaceLookup, DestinationPlaceLookup])
def test_verified_bilingual_identity_wins_over_wrong_model_translation(factory):
    good = point()
    calls = []
    def resolve(query):
        calls.append(query)
        return good
    lookup = factory(SimpleNamespace(resolve=resolve), ("People's Park Centre Singapore",))
    result = lookup.resolve('珍珠坊')
    assert result.query_text == '珍珠坊' and result.standardized_address == good.standardized_address
    assert calls == ["PEOPLE'S PARK COMPLEX", good.standardized_address]
    assert lookup.rejected_alternatives == ["People's Park Centre Singapore"]


@pytest.mark.parametrize('wrong', [point("PEOPLE'S PARK CENTRE"), point('UNRELATED BUILDING')])
def test_provider_unique_coordinate_does_not_prove_different_identity(wrong):
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=lambda query: wrong))
    assert lookup.resolve('珍珠坊').latitude is None


def test_address_roundtrip_must_preserve_named_building():
    good = point()
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=lambda query:
        good if query == "PEOPLE'S PARK COMPLEX" else point("PEOPLE'S PARK CENTRE")))
    assert lookup.resolve('珍珠坊').latitude is None


def test_exact_aliases_do_not_strip_more_specific_user_addresses():
    assert bilingual_place('珍珠坊') != bilingual_place('珍珠大厦')
    assert bilingual_place('珍珠大廈') == bilingual_place("People's Park Centre")
    assert bilingual_place('珍珠坊附近') is None
    assert bilingual_place('珍珠坊 101 Upper Cross Street') is None
    assert bilingual_place('未知商场') is None
