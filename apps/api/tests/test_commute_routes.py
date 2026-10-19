from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from api.commute.domain import (
    CommuteBatchRequest,
    Coordinate,
    RouteMode,
    RouteQuery,
    TimeSemantics,
    route_cache_key,
)
from api.commute.providers import (
    OneMapRouteProvider,
    RouteProviderConfigurationError,
    RouteProviderNoRouteError,
    RouteProviderUnsupportedError,
)
from api.domain.workflows import (
    WorkflowPhase,
    WorkflowTransitionError,
    validate_tool_proposal,
)


def _query(**changes: object) -> RouteQuery:
    values = {
        "origin": Coordinate(latitude=1.3001, longitude=103.8001),
        "destination": Coordinate(latitude=1.3101, longitude=103.8101),
        "mode": RouteMode.TRANSIT,
        "time_semantics": TimeSemantics.DEPART_AT,
        "travel_at": datetime(2026, 9, 15, 8, 30, tzinfo=ZoneInfo("Asia/Singapore")),
        "max_walk_distance_m": 800,
        "max_transfers": 2,
    }
    values.update(changes)
    return RouteQuery.model_validate(values)


def _response(payload: dict[str, object], status: int = 200) -> Mock:
    response = Mock(status_code=status, headers={"x-request-id": "route-1"})
    response.json.return_value = payload
    response.raise_for_status.return_value = None
    return response


def test_cache_key_separates_time_semantics() -> None:
    depart = _query()
    arrive = _query(time_semantics=TimeSemantics.ARRIVE_BY)
    assert route_cache_key(
        depart, provider="onemap", provider_version="v1"
    ) != route_cache_key(arrive, provider="onemap", provider_version="v1")


def test_cache_key_separates_walk_limit_and_time() -> None:
    base = _query()
    changed_walk = _query(max_walk_distance_m=1200)
    changed_time = _query(
        travel_at=datetime(2026, 9, 15, 9, 0, tzinfo=ZoneInfo("Asia/Singapore"))
    )
    keys = {
        route_cache_key(item, provider="onemap", provider_version="v1")
        for item in (base, changed_walk, changed_time)
    }
    assert len(keys) == 3


def test_route_query_requires_aware_time_and_singapore_coordinates() -> None:
    with pytest.raises(ValidationError):
        _query(travel_at=datetime.fromisoformat("2026-09-15T08:30:00"))
    with pytest.raises(ValidationError):
        _query(origin={"latitude": 2, "longitude": 103.8})


def test_onemap_requires_secret_token() -> None:
    with pytest.raises(RouteProviderConfigurationError):
        OneMapRouteProvider("").calculate(_query())


def test_onemap_arrive_by_is_explicitly_unsupported() -> None:
    with pytest.raises(RouteProviderUnsupportedError):
        OneMapRouteProvider("secret").calculate(
            _query(time_semantics=TimeSemantics.ARRIVE_BY)
        )


def test_onemap_transit_parses_leg_evidence_and_preferences() -> None:
    payload = {
        "plan": {
            "itineraries": [
                {
                    "duration": 1200,
                    "walkTime": 240,
                    "transfers": 1,
                    "legs": [
                        {
                            "mode": "WALK",
                            "duration": 240,
                            "distance": 300,
                            "from": {"name": "Home"},
                            "to": {"name": "Station"},
                        },
                        {
                            "mode": "SUBWAY",
                            "duration": 960,
                            "distance": 8000,
                            "routeShortName": "EW",
                            "agencyName": "SMRT",
                            "from": {"name": "Station"},
                            "to": {"name": "Office"},
                        },
                    ],
                }
            ]
        }
    }
    with patch(
        "api.commute.providers.httpx.get", return_value=_response(payload)
    ) as request:
        result = OneMapRouteProvider("secret").calculate(_query())
    assert result.itineraries[0].total_seconds == 1200
    assert result.itineraries[0].walking_seconds == 240
    assert result.itineraries[0].legs[1].route_name == "EW"
    assert request.call_args.kwargs["params"]["maxWalkDistance"] == "800"
    assert request.call_args.kwargs["params"]["date"] == "09-15-2026"


def test_onemap_filters_routes_above_transfer_limit() -> None:
    payload = {
        "plan": {
            "itineraries": [
                {
                    "duration": 1200,
                    "transfers": 3,
                    "legs": [{"mode": "BUS", "duration": 1200, "distance": 3000}],
                }
            ]
        }
    }
    with (
        patch("api.commute.providers.httpx.get", return_value=_response(payload)),
        pytest.raises(RouteProviderNoRouteError),
    ):
        OneMapRouteProvider("secret").calculate(_query(max_transfers=1))


def test_onemap_walk_response_has_one_walk_leg() -> None:
    payload = {"route_summary": {"total_time": 600, "total_distance": 700}}
    with patch("api.commute.providers.httpx.get", return_value=_response(payload)):
        result = OneMapRouteProvider("secret").calculate(_query(mode=RouteMode.WALK))
    assert result.itineraries[0].walking_seconds == 600
    assert result.itineraries[0].legs[0].mode == "walk"


def test_batch_is_bounded_and_deduplicated() -> None:
    payload = {
        "task_id": "11111111-1111-1111-1111-111111111111",
        "destination_id": "22222222-2222-2222-2222-222222222222",
        "listing_ids": ["33333333-3333-3333-3333-333333333333"] * 2,
        "time_semantics": "depart_at",
        "travel_at": "2026-09-15T08:30:00+08:00",
        "preference_revision": 1,
    }
    with pytest.raises(ValidationError):
        CommuteBatchRequest.model_validate(payload)


def test_batch_provider_budget_is_capped() -> None:
    payload = {
        "task_id": "11111111-1111-1111-1111-111111111111",
        "destination_id": "22222222-2222-2222-2222-222222222222",
        "listing_ids": ["33333333-3333-3333-3333-333333333333"],
        "time_semantics": "depart_at",
        "travel_at": "2026-09-15T08:30:00+08:00",
        "preference_revision": 1,
        "max_provider_calls": 11,
    }
    with pytest.raises(ValidationError):
        CommuteBatchRequest.model_validate(payload)


def test_commute_tool_is_async_strict_and_phase_gated() -> None:
    request = {
        "task_id": "11111111-1111-1111-1111-111111111111",
        "destination_id": "22222222-2222-2222-2222-222222222222",
        "listing_ids": ["33333333-3333-3333-3333-333333333333"],
        "time_semantics": "depart_at",
        "travel_at": "2026-09-15T08:30:00+08:00",
        "preference_revision": 1,
    }
    definition, _ = validate_tool_proposal(
        name="routes.calculate_commutes",
        phase=WorkflowPhase.ENRICHING,
        permissions={"listing:search"},
        parameters={"request": request},
    )
    assert definition.execution_mode == "async"
    with pytest.raises(WorkflowTransitionError):
        validate_tool_proposal(
            name="routes.calculate_commutes",
            phase=WorkflowPhase.QUERYING,
            permissions={"listing:search"},
            parameters={"request": request},
        )


def test_migration_has_privacy_freshness_and_invalidation_controls() -> None:
    migration = Path(
        "alembic/versions/20260914_0026_transit_route_cache.py"
    ).read_text()
    assert 'down_revision: str | None = "20260914_0025"' in migration
    assert "commute_destinations" in migration
    assert "commute_route_cache" in migration
    assert "time_semantics" in migration
    assert "purge_after" in migration
    assert "invalidate_commute_routes_for_geo_change" in migration
