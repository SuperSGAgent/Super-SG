"""Institution relation syntax is not an alias for a different building."""
from types import SimpleNamespace

import pytest
from test_dynamic_places import point

from api.domain.campus_references import NUS_QUERY
from api.enrichment.domain import AddressResolution
from api.services.dynamic_places import (
    DynamicPlaceLookup,
    compatible_expansion,
    contextual_child,
    reference_key,
)


@pytest.mark.parametrize('raw', ['NUS的UTown', "NUS's UTown", 'NUS’s UTown', 'NUS 的 UTown'])
def test_institution_possessive_connector_preserves_actual_child_identity(raw):
    assert contextual_child(raw) == ('UTown', NUS_QUERY)
    assert compatible_expansion(raw, 'NUS UTown')
    assert not compatible_expansion(raw, 'NUS University Hall')
    assert not compatible_expansion(raw, 'SMU UTown')
    assert reference_key('owner', 'task', raw) == reference_key('owner', 'task', 'NUS UTown')
    assert reference_key('owner', 'task', raw) != reference_key('other', 'task', 'NUS UTown')


def test_connector_provider_attempts_never_search_the_orphaned_grammatical_token():
    observed = []
    good = point('UTOWN AUDITORIUM 1')
    def resolve(query):
        observed.append(query)
        if query in {'UTown', NUS_QUERY}:
            return good
        return AddressResolution(query_text=query, precision='unresolved', ambiguous=False)
    resolved = DynamicPlaceLookup(SimpleNamespace(resolve=resolve)).resolve('NUS的UTown')
    assert resolved.query_text == 'NUS的UTown' and resolved.latitude == good.latitude
    assert '的UTown' not in observed and 'UTown' in observed


@pytest.mark.parametrize('name', ['爱的故事公寓', '的士站', "King's Road", 'NUS 21 Lower Kent Ridge Road 119077'])
def test_arbitrary_proper_names_and_precise_addresses_do_not_acquire_parent_relations(name):
    assert contextual_child(name) is None
    assert not compatible_expansion(name, 'NUS UTown')


def test_verified_owned_cache_reuses_same_child_relation_without_provider_or_ttl_extension(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from api.services.dynamic_places import OwnedPlaceLookup
    cached = point('UTOWN AUDITORIUM 1').model_copy(update={'query_text': 'NUS UTown'})
    expires = datetime.now(UTC) + timedelta(minutes=5)
    record = SimpleNamespace(owner_user_id='owner', kind='task-place:common-elastic-v2',
                             expires_at=expires, payload=cached.model_dump(mode='json'))
    key = reference_key('owner', 'task', 'NUS UTown')
    class Session:
        def connection(self): return self
        def get(self, model, requested): return record if requested == key else None
    monkeypatch.setattr('sqlalchemy.inspect', lambda _: SimpleNamespace(has_table=lambda _: True))
    class Service:
        def __init__(self, session): pass
        def _owned_task(self, owner, task): return SimpleNamespace(status='active')
        def current_destinations(self, **kwargs): return []
    monkeypatch.setattr('api.services.commutes.CommuteService', Service)
    provider = SimpleNamespace(resolve=lambda _: pytest.fail('Verified same-child cache must be reused'))
    result = OwnedPlaceLookup(Session(), user_id='owner', task_id='task', provider=provider).resolve('NUS的UTown')
    assert result.query_text == 'NUS的UTown' and result.latitude == cached.latitude
    assert record.expires_at == expires


def test_confirmed_same_child_destination_stays_ahead_of_normalized_alias_cache(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from api.services.dynamic_places import OwnedPlaceLookup
    confirmed = SimpleNamespace(raw_text='NUS UTown', confirmed_by_user=True, revision=2,
        expires_at=datetime.now(UTC)+timedelta(minutes=5), standardized_address='USER CONFIRMED ENTRANCE',
        postal_code=None, latitude=1.303, longitude=103.774, precision='building', ambiguous=False,
        candidates=[], provider='onemap', provider_version='common-elastic-v2')
    class Service:
        def __init__(self, session): pass
        def _owned_task(self, owner, task): return SimpleNamespace(status='active')
        def current_destinations(self, **kwargs): return [confirmed]
    monkeypatch.setattr('api.services.commutes.CommuteService', Service)
    provider = SimpleNamespace(resolve=lambda _: pytest.fail('Confirmed destination must win'))
    result = OwnedPlaceLookup(object(), user_id='owner', task_id='task', provider=provider).resolve("NUS's UTown")
    assert result.standardized_address == confirmed.standardized_address
    assert result.latitude == confirmed.latitude and result.query_text == "NUS's UTown"
