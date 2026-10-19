"""Provider error semantics, not live-provider acceptance."""

from unittest.mock import patch

import pytest
from test_commute_routes import _query, _response

from api.commute.providers import (
    OneMapRouteProvider,
    RouteProviderConfigurationError,
    RouteProviderError,
    RouteProviderNoRouteError,
)


@pytest.mark.parametrize(
    "payload,status",
    [
        ({}, 200),
        ({"plan": {"itineraries": []}}, 200),
        ({"error": "upstream endpoint missing"}, 404),
        ({"error": "upstream failed"}, 500),
    ],
)
def test_malformed_or_failed_provider_does_not_become_no_route(payload, status):
    with (
        patch(
            "api.commute.providers.httpx.get", return_value=_response(payload, status)
        ),
        pytest.raises(RouteProviderError) as caught,
    ):
        OneMapRouteProvider("test-only").calculate(_query())
    assert not isinstance(caught.value, RouteProviderNoRouteError)


def test_documented_explicit_no_route_is_distinct_from_generic_404():
    with (
        patch(
            "api.commute.providers.httpx.get",
            return_value=_response(
                {"error": "No driving route found between the specified locations"}, 404
            ),
        ),
        pytest.raises(RouteProviderNoRouteError),
    ):
        OneMapRouteProvider("test-only").calculate(_query())


@pytest.mark.parametrize("status", [401, 403])
def test_invalid_provider_credential_is_nonretryable_and_never_no_route(status):
    with (
        patch("api.commute.providers.httpx.get", return_value=_response({}, status)),
        pytest.raises(RouteProviderConfigurationError) as caught,
    ):
        OneMapRouteProvider("test-only").calculate(_query())
    assert not caught.value.retryable


def test_absent_provider_credential_sends_no_network_request():
    with (
        patch("api.commute.providers.httpx.get") as network,
        pytest.raises(RouteProviderConfigurationError),
    ):
        OneMapRouteProvider("").calculate(_query())
    network.assert_not_called()


@pytest.mark.parametrize(
    "missing", ["transfers", "duration", "leg_mode", "leg_distance", "leg_duration"]
)
def test_missing_measurement_never_becomes_zero_transfer_or_walking_evidence(missing):
    itinerary = {
        "duration": 600,
        "transfers": 1,
        "legs": [{"mode": "BUS", "duration": 600, "distance": 2000}],
    }
    if missing.startswith("leg_"):
        itinerary["legs"][0].pop(missing.removeprefix("leg_"))
    else:
        itinerary.pop(missing)
    with (
        patch(
            "api.commute.providers.httpx.get",
            return_value=_response({"plan": {"itineraries": [itinerary]}}),
        ),
        pytest.raises(RouteProviderError) as caught,
    ):
        OneMapRouteProvider("test-only").calculate(_query())
    assert not isinstance(caught.value, RouteProviderNoRouteError)


def test_walking_limit_is_enforced_on_returned_measurements_not_just_query_parameter():
    from api.commute.providers import RouteProviderConstraintError

    with (
        patch(
            "api.commute.providers.httpx.get",
            return_value=_response(
                {"route_summary": {"total_time": 600, "total_distance": 1001}}
            ),
        ),
        pytest.raises(RouteProviderConstraintError),
    ):
        OneMapRouteProvider("test-only").calculate(
            _query(mode="walk", max_walk_distance_m=1000)
        )
    payload = {
        "plan": {
            "itineraries": [
                {
                    "duration": 600,
                    "transfers": 0,
                    "legs": [{"mode": "WALK", "duration": 600, "distance": 1001}],
                }
            ]
        }
    }
    with (
        patch("api.commute.providers.httpx.get", return_value=_response(payload)),
        pytest.raises(RouteProviderConstraintError),
    ):
        OneMapRouteProvider("test-only").calculate(_query(max_walk_distance_m=1000))
