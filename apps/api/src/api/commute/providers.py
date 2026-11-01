from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx

from api.commute.domain import (
    Itinerary,
    RouteLeg,
    RouteQuery,
    RouteResult,
    TimeSemantics,
)

ONEMAP_ROUTE_URL = "https://www.onemap.gov.sg/api/public/routingsvc/route"


def _measured_number(value: Any) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("missing_or_invalid_route_measurement")
    return value


class RouteProviderError(RuntimeError):
    code = "ROUTE.PROVIDER_UNAVAILABLE"
    retryable = True


class RouteProviderConfigurationError(RouteProviderError):
    code = "ROUTE.PROVIDER_NOT_CONFIGURED"
    retryable = False


class RouteProviderAuthenticationError(RouteProviderConfigurationError):
    code = "ROUTE.PROVIDER_AUTHENTICATION_FAILED"


class RouteProviderUnsupportedError(RouteProviderError):
    code = "ROUTE.TIME_SEMANTICS_UNSUPPORTED"
    retryable = False


class RouteProviderNoRouteError(RouteProviderError):
    code = "ROUTE.NO_ROUTE"
    retryable = False


class RouteProviderMalformedError(RouteProviderError):
    code = "ROUTE.PROVIDER_MALFORMED"


class RouteProviderConstraintError(RouteProviderNoRouteError):
    code = "ROUTE.NO_ITINERARY_WITHIN_LIMIT"


class RouteProviderRateLimitError(RouteProviderError):
    code = "ROUTE.PROVIDER_RATE_LIMITED"


class RouteProvider(Protocol):
    name: str
    version: str

    def calculate(self, query: RouteQuery) -> RouteResult: ...


class OneMapRouteProvider:
    """Fixed-endpoint OneMap client. Arrival-time routing is not documented."""

    name = "onemap"
    version = "routing-v2"

    def __init__(self, token: str, *, timeout_seconds: float = 12.0) -> None:
        self.token = token.strip()
        self.timeout_seconds = timeout_seconds

    def calculate(self, query: RouteQuery) -> RouteResult:
        if not self.token:
            raise RouteProviderConfigurationError
        if query.time_semantics is TimeSemantics.ARRIVE_BY:
            raise RouteProviderUnsupportedError
        local_time = query.travel_at.astimezone(ZoneInfo(query.timezone))
        params: dict[str, str] = {
            "start": f"{query.origin.latitude:.6f},{query.origin.longitude:.6f}",
            "end": f"{query.destination.latitude:.6f},{query.destination.longitude:.6f}",
            "routeType": "pt" if query.mode.value == "transit" else "walk",
        }
        if query.mode.value == "transit":
            params.update(
                {
                    "date": local_time.strftime("%m-%d-%Y"),
                    "time": local_time.strftime("%H:%M:%S"),
                    "mode": "TRANSIT",
                    "maxWalkDistance": str(query.max_walk_distance_m),
                    "numItineraries": str(query.num_itineraries),
                }
            )
        from api.services.comparison_deadline import provider_get, request_timeout
        try:
            response = provider_get(
                ONEMAP_ROUTE_URL,
                params=params,
                headers={
                    "Accept": "application/json",
                    "Authorization": self.token,
                    "User-Agent": "Super-SG/1.0",
                },
                timeout=request_timeout(self.timeout_seconds),
            )
            if response.status_code in {401, 403}:
                raise RouteProviderAuthenticationError
            if response.status_code == 404:
                try:
                    failure = response.json()
                except ValueError:
                    failure = None
                message = failure.get("error") if isinstance(failure, dict) else None
                if isinstance(message, str) and re.fullmatch(
                    r"No (?:driving|walking|public transport) route found between the specified locations(?:\: (?:start|destination) location is outside the supported area)?\.?",
                    message.strip(),
                    flags=re.IGNORECASE,
                ):
                    raise RouteProviderNoRouteError
                raise RouteProviderError("unexpected_404")
            if response.status_code == 429:
                raise RouteProviderRateLimitError
            response.raise_for_status()
            payload = response.json()
        except RouteProviderError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise RouteProviderError(type(exc).__name__) from None
        request_id = response.headers.get("x-request-id")
        try:
            if query.mode.value == "transit":
                plan = payload.get("plan") if isinstance(payload, dict) else None
                raw = plan.get("itineraries") if isinstance(plan, dict) else None
                if not isinstance(raw, list) or not raw:
                    raise RouteProviderMalformedError("missing_valid_itineraries")
                if any(
                    not isinstance(item, dict)
                    or not isinstance(item.get("legs"), list)
                    or not item["legs"]
                    for item in raw[:3]
                ):
                    raise RouteProviderMalformedError("missing_leg_evidence")
                itineraries = self._transit_itineraries(payload, 100)
                if not itineraries:
                    raise RouteProviderMalformedError("no_positive_duration")
                itineraries = [
                    item
                    for item in itineraries
                    if item.transfers <= query.max_transfers
                    and sum(
                        leg.distance_meters for leg in item.legs if leg.mode == "walk"
                    )
                    <= query.max_walk_distance_m
                ]
                if not itineraries:
                    raise RouteProviderConstraintError
            else:
                itineraries = self._walking_itineraries(payload)
                if not itineraries:
                    raise RouteProviderMalformedError("missing_valid_walk_summary")
                if itineraries[0].total_distance_meters > query.max_walk_distance_m:
                    raise RouteProviderConstraintError
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise RouteProviderMalformedError(type(exc).__name__) from None
        return RouteResult(
            status="available",
            itineraries=tuple(itineraries),
            provider=self.name,
            provider_version=self.version,
            queried_at=datetime.now(UTC),
            request_id=request_id,
            evidence={
                "endpoint": "/api/public/routingsvc/route",
                "route_type": params["routeType"],
            },
        )

    @classmethod
    def _transit_itineraries(cls, payload: Any, max_transfers: int) -> list[Itinerary]:
        raw = (
            payload.get("plan", {}).get("itineraries", [])
            if isinstance(payload, dict)
            else []
        )
        results: list[Itinerary] = []
        for item in raw[:3]:
            if not isinstance(item, dict):
                continue
            transfers = _measured_number(item.get("transfers"))
            if transfers != int(transfers):
                raise ValueError("invalid_transfer_count")
            transfers = int(transfers)
            if transfers > max_transfers:
                continue
            legs = tuple(
                cls._leg(index, leg)
                for index, leg in enumerate(item.get("legs") or [], 1)
                if isinstance(leg, dict)
            )
            duration = int(_measured_number(item.get("duration")))
            if duration <= 0:
                continue
            results.append(
                Itinerary(
                    total_seconds=duration,
                    total_distance_meters=int(sum(leg.distance_meters for leg in legs)),
                    walking_seconds=int(_measured_number(item["walkTime"]))
                    if "walkTime" in item
                    else sum(
                        leg.duration_seconds for leg in legs if leg.mode == "walk"
                    ),
                    transfers=transfers,
                    legs=legs,
                )
            )
        return sorted(results, key=lambda item: item.total_seconds)

    @staticmethod
    def _leg(sequence: int, item: dict[str, Any]) -> RouteLeg:
        mode = item.get("mode")
        if not isinstance(mode, str) or mode.upper() not in {
            "WALK",
            "BUS",
            "RAIL",
            "SUBWAY",
            "TRAM",
            "FERRY",
            "CABLE_CAR",
            "GONDOLA",
            "FUNICULAR",
            "TROLLEYBUS",
            "MONORAIL",
        }:
            raise ValueError("missing_or_unknown_leg_mode")

        def timestamp(value: Any) -> datetime | None:
            if not isinstance(value, (int, float)):
                return None
            seconds = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(seconds, tz=UTC)

        return RouteLeg(
            sequence=sequence,
            mode=mode.casefold(),
            from_name=str((item.get("from") or {}).get("name") or "") or None,
            to_name=str((item.get("to") or {}).get("name") or "") or None,
            route_name=str(item.get("routeShortName") or item.get("route") or "")
            or None,
            agency_name=str(item.get("agencyName") or "") or None,
            duration_seconds=int(_measured_number(item.get("duration"))),
            distance_meters=int(_measured_number(item.get("distance"))),
            start_time=timestamp(item.get("startTime")),
            end_time=timestamp(item.get("endTime")),
        )

    @staticmethod
    def _walking_itineraries(payload: Any) -> list[Itinerary]:
        summary = payload.get("route_summary") if isinstance(payload, dict) else None
        if not isinstance(summary, dict) or int(summary.get("total_time") or 0) <= 0:
            return []
        duration = int(summary["total_time"])
        distance = int(_measured_number(summary.get("total_distance")))
        return [
            Itinerary(
                total_seconds=duration,
                total_distance_meters=distance,
                walking_seconds=duration,
                transfers=0,
                legs=(
                    RouteLeg(
                        sequence=1,
                        mode="walk",
                        duration_seconds=duration,
                        distance_meters=distance,
                    ),
                ),
            )
        ]
