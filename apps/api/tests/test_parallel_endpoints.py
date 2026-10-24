from threading import Barrier

import pytest

from api.services import journeys


def test_endpoints_overlap_without_sql_session_or_shared_provider(monkeypatch):
    barrier = Barrier(2)
    providers = [object(), object()]
    def lookup(provider, query):
        assert provider is providers[0 if query == "origin" else 1]
        barrier.wait(timeout=2)
        return query + " resolved"
    monkeypatch.setattr(journeys, "resolve_journey_endpoint", lookup)
    assert journeys.resolve_endpoint_pair(*providers, "origin", "destination") == ("origin resolved", "destination resolved")


def test_endpoint_error_still_settles_peer_and_propagates(monkeypatch):
    barrier = Barrier(2)
    settled = []
    def lookup(provider, query):
        barrier.wait(timeout=2)
        if query == "bad":
            raise ValueError("original failure")
        settled.append(query)
        return query
    monkeypatch.setattr(journeys, "resolve_journey_endpoint", lookup)
    with pytest.raises(ValueError, match="original failure"):
        journeys.resolve_endpoint_pair(object(), object(), "bad", "peer")
    assert settled == ["peer"]
