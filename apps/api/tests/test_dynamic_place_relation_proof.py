"""Generic named parent/child query hypotheses require provider composite proof."""
from types import SimpleNamespace

import pytest

from api.enrichment.domain import AddressCandidate, AddressResolution
from api.enrichment.providers import AddressProviderAuthenticationError
from api.services.dynamic_places import DynamicPlaceLookup

RAW = 'uTown的Cedar Centre'
BUILDING = 'UNIVERSITY TOWN (CEDAR CENTRE)'


def candidate(building=BUILDING, address='2 COLLEGE ROAD', latitude=1.3):
    return AddressCandidate(building=building, address=address, latitude=latitude, longitude=103.8)


def area(*candidates):
    return AddressResolution(query_text='fixture', precision='area', ambiguous=True,
        candidates=list(candidates), provider_version='common-elastic-v2')


def trusted(c=None):
    c = c or candidate()
    return AddressResolution(query_text=c.address, precision='building', ambiguous=False,
        standardized_address=c.address, latitude=c.latitude, longitude=c.longitude,
        candidates=[c], provider_version='common-elastic-v2')


def run(raw=RAW, *, observed=None, precise=None, alternatives=()):
    calls = []
    observed = area(candidate()) if observed is None else observed
    precise = trusted() if precise is None else precise
    def resolve(query):
        calls.append(query)
        if query == 'Cedar Centre':
            return observed
        if query == '2 COLLEGE ROAD':
            if isinstance(precise, Exception):
                raise precise
            return precise
        return AddressResolution(query_text=query, precision='unresolved', ambiguous=False)
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), alternatives)
    return lookup.resolve(raw), calls, lookup


@pytest.mark.parametrize('raw', ['University Town的Cedar Centre', RAW, "uTown's Cedar Centre"])
def test_exact_and_abbreviated_parent_with_exact_child_require_same_address_roundtrip(raw):
    result, calls, lookup = run(raw)
    assert calls == [raw, 'Cedar Centre', '2 COLLEGE ROAD']
    assert result.precision == 'building' and result.query_text == raw
    assert result.standardized_address == '2 COLLEGE ROAD'
    assert len(lookup.attempts) <= 4


@pytest.mark.parametrize('observed', [
    area(candidate('OTHER TOWN (CEDAR CENTRE)')),
    area(candidate('UNIVERSITY TOWN (BIRCH CENTRE)')),
    area(candidate(), candidate()),
    area(candidate(), candidate(address='3 COLLEGE ROAD')),
])
def test_foreign_parent_sibling_or_duplicate_candidates_never_elect_first(observed):
    result, calls, _ = run(observed=observed)
    assert result.precision == 'unresolved' and result.latitude is None
    assert calls == [RAW, 'Cedar Centre']


@pytest.mark.parametrize('precise', [
    area(candidate()),
    trusted(candidate(address='3 COLLEGE ROAD')),
    trusted(candidate(building='OTHER TOWN (CEDAR CENTRE)')),
    trusted(candidate(building='UNIVERSITY TOWN (BIRCH CENTRE)')),
    trusted(candidate(building='UNIVERSITY TOWN (CEDAR CENTRE) (OTHER CAMPUS)')),
    trusted(candidate(latitude=1.4)),
])
def test_area_or_corrupt_roundtrip_does_not_publish(precise):
    result, calls, _ = run(precise=precise)
    assert calls == [RAW, 'Cedar Centre', '2 COLLEGE ROAD']
    assert result.latitude is None and result.precision == 'unresolved'


def test_authentication_error_stops_without_alternative_or_success_conversion():
    calls = []
    def resolve(query):
        calls.append(query)
        raise AddressProviderAuthenticationError
    with pytest.raises(AddressProviderAuthenticationError):
        DynamicPlaceLookup(SimpleNamespace(resolve=resolve), ['University Town']).resolve(RAW)
    assert calls == [RAW]
    with pytest.raises(AddressProviderAuthenticationError):
        run(precise=AddressProviderAuthenticationError())


def test_digit_address_is_not_a_named_relation_or_child_hypothesis():
    result, calls, _ = run('2 College Road的Cedar Centre')
    assert result.precision == 'unresolved'
    assert calls == ['2 College Road的Cedar Centre']


def test_even_trusted_child_requires_parent_identity_and_exact_address_roundtrip():
    result, calls, _ = run(observed=trusted())
    assert result.precision == 'building'
    assert calls == [RAW, 'Cedar Centre', '2 COLLEGE ROAD']
    foreign, calls, _ = run(observed=trusted(candidate('OTHER TOWN (CEDAR CENTRE)')))
    assert foreign.precision == 'unresolved' and calls == [RAW, 'Cedar Centre']


def test_original_four_attempt_two_alternative_bound_cannot_be_extended():
    result, calls, lookup = run(observed=area(candidate('OTHER TOWN (CEDAR CENTRE)')),
        alternatives=('uTown的Cedar-Centre', 'uTown的Cedar.Centre', 'must not be called'))
    assert result.precision == 'unresolved'
    assert calls == [RAW, 'Cedar Centre', 'uTown的Cedar-Centre', 'uTown的Cedar.Centre']
    assert len(lookup.attempts) == 4 and len(lookup.alternatives) == 2
