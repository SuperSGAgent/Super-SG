"""Reference evidence is useful without turning a station into a property."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_advisor_routes_postgres import FixtureProvider, case, engine
from test_conversation_commutes import answer, observed, set_anchor

from api.domain.reference_points import origin_reference_points
from api.enrichment.domain import AddressCandidate, AddressResolution
from api.persistence.models import (
    CommuteRouteCache,
    ListingObservation,
    PropertyGeoFact,
    UserTask,
)
from api.services.commutes import PreferenceRevisionStaleError
from api.services.conversation_agent import validate_answer
from api.services.reference_commutes import reference_candidate_commute

__all__ = ["case", "engine"]


def test_native_reference_fields_only_and_specific_address_precedes_station():
    points = origin_reference_points(
        "Jurong East",
        {
            "source_details": {
                "address": "10 Jurong East Street 12",
                "mrt": "Jurong East",
            },
            "description": "opposite Chinatown MRT",
        },
    )
    assert points[0].basis == "advertised_address"
    assert points[1].label == "Jurong East MRT"
    assert len(points) == 2
    assert not origin_reference_points(None, {"description": "Chinatown MRT"})


def test_distinct_advertised_stations_are_not_silently_the_nearest_one():
    points = origin_reference_points(
        None, {"source_details": {"mrt": "Jurong East, Chinatown"}}
    )
    assert [p.label for p in points] == ["Jurong East MRT", "Chinatown MRT"]
    assert not origin_reference_points("Unspecified location", {})


def reference_observed():
    t = observed()
    t.observations["source-1"].update(
        {
            "verified_route": False,
            "measured_reference_route": True,
            "measurement_scope": "reference_endpoints_not_property_doorstep",
        }
    )
    t.observations["source-1"]["route"]["itineraries"] = [{"total_seconds": 1980}]
    return t


def test_reference_numeric_claim_is_scoped_and_actual_alternative_is_supported():
    validate_answer(answer(), reference_observed())
    validate_answer(answer("站间参考路线约33分钟", 33), reference_observed())
    with pytest.raises(ValueError, match="REFERENCE_ROUTE_SCOPE_REQUIRED"):
        validate_answer(answer("这套房到公司通勤49分钟", 49), reference_observed())
    with pytest.raises(ValueError, match="DURATION_MISMATCH"):
        validate_answer(answer("参考路线约20分钟", 20), reference_observed())


def test_reference_cannot_bypass_expiry_citation_or_state_binding():
    t = reference_observed()
    t.observations["source-1"]["route"]["expires_at"] = "2020-01-01T00:00:00+00:00"
    with pytest.raises(ValueError, match="EXPIRED"):
        validate_answer(answer(), t)
    with pytest.raises(ValueError, match="SOURCE_NOT_CITED"):
        validate_answer(
            answer().model_copy(update={"citations": ()}), reference_observed()
        )
    t = reference_observed()
    t.observations["source-1"]["preference_identity"] = "old-state"
    with pytest.raises(ValueError, match="CONTEXT_CHANGED"):
        validate_answer(answer(), t)


def source_reference(case, prose_field=None):
    # Append a real immutable observation, never mutate prior source evidence.
    with Session(case.engine) as s, s.begin():
        from api.services.search import rebuild_search_projection

        old = s.scalar(
            select(ListingObservation).where(
                ListingObservation.listing_id == case.ids[0]
            )
        )
        fields = {
            c.name: getattr(old, c.name)
            for c in old.__table__.columns
            if c.name
            not in {"id", "created_at", "observed_at", "normalization_metadata"}
        }
        new = ListingObservation(
            **fields,
            observed_at=datetime.now(UTC),
            normalization_metadata={} if prose_field else {"source_details": {"mrt": "Jurong East"}},
        )
        if prose_field:
            new.address = None
            setattr(new, prose_field, "花拉公园地铁站普通房，近SMU")
        s.add(new)
        s.flush()
        rebuild_search_projection(s)


def address_provider(callback=None):
    def resolve(text):
        if callback:
            callback()
        return AddressResolution(
            query_text=text,
            standardized_address=text,
            latitude=1.33,
            longitude=103.74,
            precision="building",
            ambiguous=False,
            provider="onemap",
            provider_version="common-elastic-v2",
            candidates=[
                AddressCandidate(
                    address=text, building=text, latitude=1.33, longitude=103.74
                )
            ],
        )

    return SimpleNamespace(resolve=resolve)


def run(case, provider, lookup=None, **kw):
    from api.domain.preferences import PreferenceState

    with Session(case.engine) as s:
        task = s.get(UserTask, case.task_id)
        return reference_candidate_commute(
            s,
            user_id=case.owner,
            task_id=case.task_id,
            preference_revision=1,
            listing_id=case.ids[0],
            anchor="Public UAT destination",
            state=PreferenceState.model_validate(task.preference_state),
            address_provider=lookup or address_provider(),
            route_provider=provider,
            **kw,
        )


def snapshot(case):
    with Session(case.engine) as s:
        return (
            dict(s.get(UserTask, case.task_id).preference_state),
            s.scalar(select(func.count()).select_from(PropertyGeoFact)),
            s.scalar(select(func.count()).select_from(CommuteRouteCache)),
        )


def test_pg_reference_has_real_itinerary_but_no_property_or_precise_cache_write(case):
    set_anchor(case)
    source_reference(case)
    before = snapshot(case)
    provider = FixtureProvider()
    result = run(case, provider)
    assert result["status"] == "succeeded" and result["measured_reference_route"]
    assert result["verified_route"] is False
    assert result["route"]["total_minutes"] == 40 and provider.calls == 1
    assert result["origin_reference"]["basis"] == "advertised_station"
    assert len(result["missing_access_legs"]) == 2
    assert before == snapshot(case)


def test_pg_reference_rejects_stale_revision_before_and_after_route_io(case):
    set_anchor(case)
    source_reference(case)

    def change():
        with Session(case.engine) as s, s.begin():
            s.get(UserTask, case.task_id).preference_revision = 2

    provider = FixtureProvider(change)
    with pytest.raises(PreferenceRevisionStaleError):
        run(case, provider)
    assert provider.calls == 1
    provider = FixtureProvider()
    with pytest.raises(PreferenceRevisionStaleError):
        run(case, provider)
    assert provider.calls == 0


def test_pg_reference_checks_again_after_address_resolution_before_route_spend(case):
    set_anchor(case)
    source_reference(case)

    def change():
        with Session(case.engine) as s, s.begin():
            s.get(UserTask, case.task_id).preference_revision = 2

    provider = FixtureProvider()
    with pytest.raises(PreferenceRevisionStaleError):
        run(case, provider, lookup=address_provider(change))
    assert provider.calls == 0


def test_pg_reference_unavailable_is_not_empty_inventory_or_fake_measurement(case):
    from api.commute.domain import RouteResult

    set_anchor(case)
    source_reference(case)
    provider = SimpleNamespace(
        calculate=lambda q: RouteResult(
            status="unavailable",
            provider="onemap",
            provider_version="routing-v2",
            queried_at=datetime.now(UTC),
        )
    )
    before = snapshot(case)
    result = run(case, provider)
    assert result["status"] == "unavailable" and "route" not in result
    assert "不代表" in result["message"] and before == snapshot(case)


def test_pg_public_controller_falls_back_without_precise_origin(case):
    from api.persistence.models import ListingSearchDocument
    from api.services.commutes import CommuteService
    from api.services.conversation_commutes import check_candidate_commute

    set_anchor(case)
    source_reference(case)
    with Session(case.engine) as s, s.begin():
        fact = CommuteService(s)._origin(case.ids[0])
        s.get(PropertyGeoFact, fact.id).is_current = False
    before = snapshot(case)
    with Session(case.engine) as s:
        doc = s.get(ListingSearchDocument, case.ids[0])
        result = check_candidate_commute(
            s,
            user_id=case.owner,
            task_id=case.task_id,
            preference_revision=1,
            listing_id=case.ids[0],
            address_provider=address_provider(),
            route_provider=FixtureProvider(),
            qualified_pool={
                str(doc.listing_id): {"observation_id": str(doc.observation_id)}
            },
        )
    assert result["measured_reference_route"] and not result["verified_route"]
    assert before == snapshot(case)


def test_pg_reference_catalog_and_qualified_pool_reject_before_provider_spend(case):
    set_anchor(case)
    source_reference(case)
    provider = FixtureProvider()
    with pytest.raises(PreferenceRevisionStaleError):
        run(case, provider, catalog_fence="stale-catalog")
    with pytest.raises(ValueError, match="OUTSIDE_QUALIFIED_POOL"):
        run(case, provider, qualified_pool={})
    assert provider.calls == 0


def test_pg_reference_provider_failure_preserves_state_and_no_fabricated_cache(case):
    from api.commute.providers import RouteProviderError

    set_anchor(case)
    source_reference(case)

    class Failing(FixtureProvider):
        def calculate(self, query):
            raise RouteProviderError("timeout")

    before = snapshot(case)
    with pytest.raises(RouteProviderError):
        run(case, Failing())
    assert before == snapshot(case)


def test_pg_compares_two_source_origins_keeps_both_proofs_and_chooses_measured_mean(case, monkeypatch):
    from api.domain.reference_points import ReferencePoint
    from api.services import reference_commutes

    set_anchor(case)
    source_reference(case)
    points = (ReferencePoint("Jurong East MRT", "Jurong East MRT", "advertised_station", "title"),
              ReferencePoint("Chinatown MRT", "Chinatown MRT", "advertised_station", "description"),
              ReferencePoint("Lavender MRT", "Lavender MRT", "advertised_station", "description"))
    monkeypatch.setattr(reference_commutes, "load_bundles", lambda *a: {})
    monkeypatch.setattr(reference_commutes, "origin_reference_points", lambda *a, **kw: points)
    base = address_provider()
    def resolve(query):
        result = base.resolve(query)
        return result.model_copy(update={"latitude": 1.3009 if "CHINATOWN" in query else 1.33})
    provider = FixtureProvider()
    before = snapshot(case)
    result = run(case, provider, SimpleNamespace(resolve=resolve))
    assert provider.calls == 2
    assert result["origin_reference"]["label"] == "Chinatown MRT"
    assert result["route"]["comparison"]["mean_minutes"] == 10
    assert len(result["origin_measurements"]) == 2
    assert result["other_origin_references_not_compared"] == ["Lavender MRT"]
    assert result["origin_comparison"]["measured_reference_count"] == 2
    assert result["verified_route"] is False and before == snapshot(case)


@pytest.mark.parametrize("field", ["title", "description"])
def test_pg_title_or_description_station_reaches_actual_route_without_geo_writes(case, field):
    set_anchor(case)
    source_reference(case, field)
    before = snapshot(case)
    provider = FixtureProvider()
    queries = []
    lookup = address_provider()
    def resolve(query):
        queries.append(query)
        return lookup.resolve(query)
    result = run(case, provider, SimpleNamespace(resolve=resolve))
    assert result["status"] == "succeeded" and provider.calls == 1
    assert result["origin_reference"]["query"] == "花拉公园地铁站"
    assert result["origin_reference"]["source_field"] == field
    assert queries[0] == "FARRER PARK MRT STATION"
    assert before == snapshot(case)
