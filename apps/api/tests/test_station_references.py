"""A district reference is not a precise employer or a property's coordinates."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_advisor_ranking import inventory
from test_progressive_recommendations import _listing
from test_rental_constraint_fidelity import preference

from api.commute.advisor_evaluation import apply_route_evidence
from api.domain.location_catalog import station_reference
from api.domain.preferences import PreferenceState
from api.domain.search import CandidateEligibility
from api.enrichment.domain import AddressCandidate, AddressResolution
from api.services.location_references import StationReferenceLookup


@pytest.mark.parametrize(
    "raw,name",
    [
        ("jurong east", "JURONG EAST"),
        ("裕廊东", "JURONG EAST"),
        ("牛车水", "CHINATOWN"),
        ("Chinatown", "CHINATOWN"),
    ],
)
def test_registered_district_defaults_to_disclosed_station(raw, name):
    ref = station_reference(raw)
    assert ref.assumed and ref.query == name + " MRT STATION"
    assert "参考点" in ref.disclosure()


@pytest.mark.parametrize(
    "raw",
    [
        "10 Jurong East Street 12 609690",
        "International Business Park Tower 2",
        "NUS school of computing",
        "牛车水珍珠坊",
    ],
)
def test_specific_endpoint_never_collapses_to_area(raw):
    assert station_reference(raw) is None


def test_explicit_station_is_not_assumed_employer():
    assert station_reference("Jurong East MRT").assumed is False


def test_station_complex_uses_unique_full_endpoint_not_exit_or_shared_postal():
    station = AddressCandidate(
        address="10 ROAD STATION (EW24) SINGAPORE 609690",
        building="JURONG EAST MRT STATION (EW24)",
        postal_code="609690",
        latitude=1.33,
        longitude=103.74,
    )
    exit = station.model_copy(
        update={"address": "EXIT A", "building": "JURONG EAST MRT STATION EXIT A"}
    )
    calls = []

    def resolve(query):
        calls.append(query)
        if query == "JURONG EAST MRT STATION":
            return AddressResolution(
                query_text=query,
                precision="unresolved",
                ambiguous=True,
                candidates=[exit, station],
                provider_version="common-elastic-v2",
            )
        assert query == station.address
        return AddressResolution(
            query_text=query,
            standardized_address=query,
            precision="building",
            ambiguous=False,
            latitude=station.latitude,
            longitude=station.longitude,
            candidates=[station],
            provider_version="common-elastic-v2",
        )

    result = StationReferenceLookup(SimpleNamespace(resolve=resolve)).resolve("裕廊东")
    assert result.latitude == 1.33 and result.query_text == "裕廊东"
    assert calls == ["JURONG EAST MRT STATION", station.address]


def test_untrusted_or_missing_station_result_cannot_publish_coordinates():
    result = AddressResolution(
        query_text="x",
        standardized_address="x",
        precision="building",
        ambiguous=False,
        latitude=1.33,
        longitude=103.74,
        provider="untrusted",
    )
    actual = StationReferenceLookup(SimpleNamespace(resolve=lambda q: result)).resolve(
        "牛车水"
    )
    assert actual.latitude is None


@pytest.mark.parametrize("strength", ["hard", "soft"])
def test_measured_route_to_assumed_mrt_does_not_satisfy_actual_workplace_limit(
    strength,
):
    state = PreferenceState(
        revision=1, values=(preference("commute.max_minutes", 30, strength),)
    )
    row = _listing(rent=1300, eligibility=CandidateEligibility.NEEDS_CONFIRMATION)
    route = SimpleNamespace(
        id=uuid4(),
        status="available",
        total_seconds=600,
        evidence={"destination_reference": {"assumed": True}},
    )
    found = apply_route_evidence(state, inventory(row), {row.listing_id: route})
    assert found.listings[0].screening.decisions[-1].status.value == "UNKNOWN"
    assert "参考点" in found.listings[0].screening.decisions[-1].explanation


def test_station_generic_placeholder_does_not_exhaust_bounded_reference_attempt():
    placeholder = AddressCandidate(
        address="151 NEW BRIDGE ROAD CHINATOWN MRT STATION",
        building="CHINATOWN MRT STATION",
        latitude=1.28,
        longitude=103.84,
    )
    specific = placeholder.model_copy(
        update={
            "address": "91 UPPER CROSS STREET CHINATOWN MRT STATION (DT19) SINGAPORE 058362",
            "building": "CHINATOWN MRT STATION (DT19)",
            "postal_code": "058362",
        }
    )
    calls = []

    def resolve(query):
        calls.append(query)
        if query == "CHINATOWN MRT STATION":
            return AddressResolution(
                query_text=query,
                precision="unresolved",
                ambiguous=True,
                candidates=[placeholder, specific],
                provider_version="common-elastic-v2",
            )
        assert query == specific.address
        return AddressResolution(
            query_text=query,
            standardized_address=query,
            precision="building",
            latitude=specific.latitude,
            longitude=specific.longitude,
            ambiguous=False,
            candidates=[specific],
            provider_version="common-elastic-v2",
        )

    result = StationReferenceLookup(
        SimpleNamespace(resolve=resolve), max_candidate_attempts=1
    ).resolve("牛车水")
    assert result.latitude is not None and calls == [
        "CHINATOWN MRT STATION",
        specific.address,
    ]
