"""A trip is not a housing search, and a place result is not a route."""

from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_advisor_routes_postgres import FixtureProvider, case, engine
from test_conversation_commutes import answer, observed

from api.domain.conversation_agent import (
    AgentStep,
    ConversationContext,
    ItineraryReference,
)
from api.domain.journeys import JourneyEndpoint, JourneyState, PlanJourney
from api.domain.preferences import PreferenceState
from api.enrichment.domain import AddressCandidate, AddressResolution
from api.persistence.models import CommuteRouteCache, PropertyGeoFact, UserTask
from api.services.commutes import CommuteNotFoundError, PreferenceRevisionStaleError
from api.services.conversation_agent import validate_answer
from api.services.conversation_tools import ConversationTools
from api.services.conversation_transport import native_tool_specs
from api.services.journeys import plan_journey, resolve_journey_endpoint

__all__ = ["case", "engine"]


def trip():
    return JourneyState(
        origin=JourneyEndpoint(query="570408", evidence_quote="我住570408"),
        destination=JourneyEndpoint(query="609930", evidence_quote="去609930"),
    )


def lookup():
    calls = []

    def resolve(query):
        calls.append(query)
        return AddressResolution(
            query_text=query,
            standardized_address=query,
            latitude=1.3633,
            longitude=103.8348,
            precision="postal",
            ambiguous=False,
            provider_version="common-elastic-v2",
        )

    return SimpleNamespace(resolve=resolve, calls=calls)


def test_trip_endpoint_reuse_case_and_confirmation_keep_rental_preferences_unchanged():
    c = ConversationContext(
        preferences=PreferenceState(),
        recent_dialogue=(
            {"role": "user", "content": "我住在570408，去jurong east"},
            {"role": "assistant", "content": "你指的是The Strategy吗？"},
        ),
    )
    t = ConversationTools(c, message="是的", message_id="yes")
    x = t.journey_input(
        PlanJourney(tool="journey.plan", origin="570408", destination="Jurong East")
    )
    assert (
        x.origin.evidence_quote == "570408"
        and x.destination.evidence_quote == "jurong east"
    )
    t.journey = x
    y = t.journey_input(
        PlanJourney(
            tool="journey.plan", destination="The Strategy", destination_evidence="是的"
        )
    )
    assert y.origin == x.origin and y.destination.query == "The Strategy"
    assert not t.state.values and not t.patch.operations
    with pytest.raises(ValueError, match="EVIDENCE"):
        t.journey_input(PlanJourney(tool="journey.plan", origin="unmentioned origin"))


def test_both_transports_expose_route_only_when_admitted():
    from api.domain.rental_need_changes import (
        ConversationWireStep,
        LegacyConversationWireStep,
    )

    payload = {
        "action": "tools",
        "calls": [
            {"tool": "journey.plan", "origin": "570408", "destination": "Jurong East"}
        ],
    }
    assert isinstance(
        ConversationWireStep.model_validate(payload).calls[0], PlanJourney
    )
    with pytest.raises(ValueError):
        LegacyConversationWireStep.model_validate(payload)
    names = lambda enabled: {
        x["function"]["name"] for x in native_tool_specs(allow_commute=enabled)
    }
    assert "plan_journey" in names(True) and "plan_journey" not in names(False)


def test_place_only_cannot_authorize_non_numeric_line_instructions():
    t = observed()
    t.observations["source-1"] = {"tool": "places.lookup"}
    with pytest.raises(ValueError, match="UNSUPPORTED_ITINERARY"):
        validate_answer(
            AgentStep(
                action="answer",
                reply="从光明山站搭汤申—东海岸线，在Caldecott换环线。",
                citations=["source-1"],
            ),
            t,
        )
    validate_answer(
        AgentStep(action="answer", reply="地点已查到，但还没有实际路线结果。"), t
    )


def itinerary_answer(text="乘TE线到Napier，再搭105巴士，换乘一次。"):
    return AgentStep(
        action="answer",
        reply=text,
        citations=["source-1"],
        itinerary_references=[ItineraryReference(text=text, source="source-1")],
    )


def itinerary_source():
    t = observed()
    t.observations["source-1"]["route"]["itineraries"] = [
        {"transfers": 1, "legs": [{"route_name": "TE"}, {"route_name": "105"}]}
    ]
    return t


def test_actual_line_bus_and_transfer_claims_need_current_cited_itinerary():
    validate_answer(itinerary_answer(), itinerary_source())
    for text, code in [
        ("乘EW线到Napier。", "LINE_NOT_RETURNED"),
        ("搭186巴士。", "BUS_NOT_RETURNED"),
        ("换乘两次。", "TRANSFERS_MISMATCH"),
    ]:
        with pytest.raises(ValueError, match=code):
            validate_answer(itinerary_answer(text), itinerary_source())
    t = itinerary_source()
    t.observations["source-1"]["route"]["expires_at"] = "2020-01-01T00:00:00+00:00"
    with pytest.raises(ValueError, match="EXPIRED"):
        validate_answer(itinerary_answer(), t)
    with pytest.raises(ValueError, match="CITED"):
        validate_answer(
            itinerary_answer().model_copy(update={"citations": ()}), itinerary_source()
        )


def snapshot(case):
    with Session(case.engine) as s:
        return (
            s.get(UserTask, case.task_id).preference_state,
            s.scalar(select(func.count()).select_from(PropertyGeoFact)),
            s.scalar(select(func.count()).select_from(CommuteRouteCache)),
        )


def run(case, *, journey=None, provider=None, address=None, user=None, revision=1):
    with Session(case.engine) as s:
        return plan_journey(
            s,
            user_id=user or case.owner,
            task_id=case.task_id,
            preference_revision=revision,
            journey=journey or trip(),
            address_provider=address or lookup(),
            route_provider=provider or FixtureProvider(),
        )


def test_pg_point_to_point_no_listing_or_saved_destination_or_geo_writes(
    case, monkeypatch
):
    from api.services.commutes import CommuteService

    monkeypatch.setattr(
        CommuteService,
        "_origin",
        lambda *a: (_ for _ in ()).throw(AssertionError("No housing origin allowed")),
    )
    before = snapshot(case)
    p = FixtureProvider()
    result = run(case, provider=p)
    assert (
        result["status"] == "succeeded"
        and result["measured_reference_route"]
        and not result["verified_route"]
    )
    assert result["route"]["total_minutes"] == 40 and p.calls == 1
    assert result["journey_input"]["origin"][
        "query"
    ] == "570408" and before == snapshot(case)
    assert "08:30" in result["assumptions"]


@pytest.mark.parametrize(
    "updates", [{"mode": "drive"}, {"mode": "cycle"}, {"time_semantics": "arrive_by"}]
)
def test_unsupported_semantics_do_not_spend_provider_or_change_mode(case, updates):
    p = FixtureProvider()
    a = lookup()
    r = run(case, provider=p, address=a, journey=trip().model_copy(update=updates))
    assert r["status"] == "unsupported" and p.calls == 0 and not a.calls


def test_missing_endpoint_returns_context_without_fabricated_route(case):
    p = FixtureProvider()
    r = run(case, provider=p, journey=JourneyState(origin=trip().origin))
    assert (
        r["status"] == "needs_endpoint"
        and r["missing"] == "destination"
        and p.calls == 0
    )
    assert r["journey_input"]["origin"]["query"] == "570408" and "route" not in r


def test_pg_owner_and_inflight_revision_fences(case):
    p = FixtureProvider()
    with pytest.raises(CommuteNotFoundError):
        run(case, user="foreign", provider=p)
    assert p.calls == 0

    def change():
        with Session(case.engine) as s, s.begin():
            s.get(UserTask, case.task_id).preference_revision = 2

    p = FixtureProvider(change)
    with pytest.raises(PreferenceRevisionStaleError):
        run(case, provider=p)
    assert p.calls == 1


@pytest.mark.parametrize(
    "query",
    [
        "The Strategy",
        "The Strategy，2 International Business Park",
        "2 International Business Park, The Strategy",
        "2 International Business Park的The Strategy",
        "The Strategy 的 2 International Business Park",
        "The Strategy, 2 International Business Park, Singapore 609930",
    ],
)
def test_exact_building_candidate_re_resolution_not_arbitrary_campus_selection(query):
    c = AddressCandidate(
        address="2 INTERNATIONAL BUSINESS PARK THE STRATEGY SINGAPORE 609930",
        building="THE STRATEGY",
        block="2",
        road="INTERNATIONAL BUSINESS PARK",
        latitude=1.33,
        longitude=103.74,
        postal_code="609930",
    )
    calls = []

    import re

    original_query = re.sub(r"(?<=[A-Za-z0-9])\s*的\s*(?=[A-Za-z0-9])", " ", query)

    def resolve(query):
        calls.append(query)
        if query == original_query or query == "609930":
            return AddressResolution(
                query_text=query,
                precision="area",
                ambiguous=True,
                candidates=[c],
                provider_version="common-elastic-v2",
            )
        assert query == c.address
        return AddressResolution(
            query_text=query,
            standardized_address=c.address,
            precision="building",
            ambiguous=False,
            latitude=c.latitude,
            longitude=c.longitude,
            provider_version="common-elastic-v2",
        )

    assert (
        resolve_journey_endpoint(SimpleNamespace(resolve=resolve), query).latitude
        is not None
    )
    assert calls == ["609930" if "609930" in query else original_query, c.address]


def test_trip_change_invalidates_previous_trip_route_even_when_rental_state_unchanged():
    t = itinerary_source()
    t.journey = trip()
    t.observations["source-1"]["journey_input"] = trip().model_dump(mode="json")
    validate_answer(itinerary_answer(), t)
    t.journey = trip().model_copy(
        update={
            "destination": JourneyEndpoint(
                query="Jurong East", evidence_quote="改去Jurong East"
            )
        }
    )
    with pytest.raises(ValueError, match="JOURNEY_CHANGED"):
        validate_answer(itinerary_answer(), t)
    with pytest.raises(ValueError, match="JOURNEY_CHANGED"):
        validate_answer(answer(), t)


def test_unknown_or_out_of_range_itinerary_leg_never_authorizes_reply():
    t = itinerary_source()
    a = itinerary_answer()
    ref = a.itinerary_references[0].model_copy(update={"leg_indices": (99,)})
    with pytest.raises(ValueError, match="LEG_NOT_RETURNED"):
        validate_answer(a.model_copy(update={"itinerary_references": (ref,)}), t)
    ref = a.itinerary_references[0].model_copy(update={"itinerary_index": 2})
    with pytest.raises(ValueError, match="ITINERARY_NOT_RETURNED"):
        validate_answer(a.model_copy(update={"itinerary_references": (ref,)}), t)


def test_tool_result_carries_same_state_identity_required_by_reply_validator(
    monkeypatch,
):
    from uuid import uuid4

    import api.services.journeys as module
    from api.domain.preference_identity import state_identity

    monkeypatch.setattr(
        module,
        "plan_journey",
        lambda *a, **k: {
            "status": "succeeded",
            "journey_input": k["journey"].model_dump(mode="json"),
        },
    )
    t = ConversationTools(
        ConversationContext(preferences=PreferenceState()),
        message="我从570408到609930",
        message_id="state-proof",
        user_id="owner",
        task_id=uuid4(),
    )
    result = t.execute(
        PlanJourney(tool="journey.plan", origin="570408", destination="609930")
    )
    assert result["preference_identity"] == state_identity(t.state)


def test_postal_shared_only_by_same_registered_station_uses_disclosed_station_reference():
    station = AddressCandidate(
        address="10 ROAD JURONG EAST MRT STATION (EW24 / NS1) SINGAPORE 609690",
        building="JURONG EAST MRT STATION (EW24 / NS1)",
        latitude=1.33,
        longitude=103.74,
        postal_code="609690",
    )
    future = station.model_copy(
        update={
            "building": "JURONG EAST MRT STATION (JE5)",
            "address": "ROAD JURONG EAST MRT STATION (JE5)",
        }
    )

    def resolve(query):
        if query == "609690":
            return AddressResolution(
                query_text=query,
                precision="area",
                ambiguous=True,
                candidates=[station, future],
                provider_version="common-elastic-v2",
            )
        return AddressResolution(
            query_text=query,
            precision="building",
            ambiguous=False,
            standardized_address=station.address,
            latitude=station.latitude,
            longitude=station.longitude,
            candidates=[station],
            provider_version="common-elastic-v2",
        )

    result = resolve_journey_endpoint(SimpleNamespace(resolve=resolve), "609690")
    assert (
        result.latitude is not None and result.query_text == "JURONG EAST MRT STATION"
    )


@pytest.mark.parametrize(
    "query",
    [
        "The Strategy, 3 International Business Park",
        "The Strategy, 2 International Business Park, Singapore 609931",
        "The Strategy, 2 Different Road",
        "near The Strategy, 2 International Business Park",
    ],
)
def test_composite_endpoint_does_not_discard_conflicting_address_spans(query):
    c = AddressCandidate(
        address="2 INTERNATIONAL BUSINESS PARK THE STRATEGY SINGAPORE 609930",
        building="THE STRATEGY",
        block="2",
        road="INTERNATIONAL BUSINESS PARK",
        postal_code="609930",
        latitude=1.33,
        longitude=103.74,
    )
    calls = []

    def resolve(q):
        calls.append(q)
        return AddressResolution(
            query_text=q,
            precision="area",
            ambiguous=True,
            candidates=[c],
            provider_version="fixture",
        )

    result = resolve_journey_endpoint(SimpleNamespace(resolve=resolve), query)
    assert result.ambiguous and result.latitude is None
    assert calls == ["609931" if "609931" in query else query]


def test_reused_measurement_expiry_binds_original_provider_time_not_new_reply_time(case):
    from datetime import UTC, datetime, timedelta
    stamp = datetime.now(UTC) - timedelta(minutes=2)
    class FixedMeasurement(FixtureProvider):
        def calculate(self, query):
            return super().calculate(query).model_copy(update={"queried_at": stamp})
    first = run(case, provider=FixedMeasurement())
    second = run(case, provider=FixedMeasurement())
    expected = (stamp + timedelta(minutes=15)).isoformat()
    assert first["route"]["expires_at"] == second["route"]["expires_at"] == expected
