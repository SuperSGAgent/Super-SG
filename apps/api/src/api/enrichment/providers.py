from __future__ import annotations

import re
from typing import Any, Protocol

import httpx

from api.enrichment.domain import AddressCandidate, AddressResolution

ONEMAP_SEARCH_URL = "https://www.onemap.gov.sg/api/common/elastic/search"


class AddressProviderError(RuntimeError):
    code = "ENRICHMENT.ADDRESS_PROVIDER_UNAVAILABLE"
    retryable = True


class AddressProviderAuthenticationError(AddressProviderError):
    code = "ENRICHMENT.ADDRESS_AUTHENTICATION_FAILED"
    retryable = False


class AddressProviderRateLimitError(AddressProviderError):
    code = "ENRICHMENT.ADDRESS_RATE_LIMITED"


class AddressProviderServerError(AddressProviderError):
    code = "ENRICHMENT.ADDRESS_SERVER_ERROR"



class AddressProvider(Protocol):
    def resolve(self, query: str) -> AddressResolution: ...


def _identity(value: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", value.casefold()).split())


class OneMapAddressProvider:
    """Fixed endpoint; uniqueness is proven by complete provider metadata, not hints."""

    def __init__(self, *, timeout_seconds: float = 8.0, token: str = "") -> None:
        self.timeout_seconds = timeout_seconds
        self.token = token

    def resolve(self, query: str) -> AddressResolution:
        normalized = query.strip()
        if not normalized or len(normalized) > 500:
            raise ValueError("address query must contain 1 to 500 characters")
        headers = {"Accept": "application/json", "User-Agent": "Super-SG/1.0"}
        if self.token:
            headers["Authorization"] = self.token
        from api.services.comparison_deadline import provider_get, request_timeout
        try:
            response = provider_get(
                ONEMAP_SEARCH_URL,
                params={
                    "searchVal": normalized,
                    "returnGeom": "Y",
                    "getAddrDetails": "Y",
                    "pageNum": "1",
                },
                headers=headers,
                timeout=request_timeout(self.timeout_seconds),
            )
            if response.status_code in {401, 403}:
                raise AddressProviderAuthenticationError
            if response.status_code == 429:
                raise AddressProviderRateLimitError
            if response.status_code >= 500:
                raise AddressProviderServerError
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            # Never include a provider body, URL query or credential in the error.
            raise AddressProviderError(type(exc).__name__) from None
        if not isinstance(payload, dict) or not isinstance(
            payload.get("results"), list
        ):
            raise AddressProviderError("invalid_response")
        results = payload["results"]
        parsed = [self._candidate(item) for item in results]
        candidates = [item for item in parsed if item is not None][:5]
        complete_unique = (
            all(
                type(payload.get(key)) is int
                for key in ("found", "totalNumPages", "pageNum")
            )
            and payload.get("found") == 1
            and payload.get("totalNumPages") == 1
            and payload.get("pageNum") == 1
            and len(results) == 1
            and len(candidates) == 1
        )
        selected = candidates[0] if complete_unique else None
        postal_query = bool(re.fullmatch(r"\d{6}", normalized))
        precision = "unresolved"
        if selected is not None:
            if postal_query and selected.postal_code == normalized:
                precision = "postal"
            elif not postal_query:
                expected = _identity(normalized)
                block_road = _identity(f"{selected.block or ''} {selected.road or ''}")
                building = _identity(selected.building or "")
                if (
                    (selected.block and selected.road and expected == block_road)
                    or (building and building != "nil" and expected == building)
                    or (
                        selected.block
                        and selected.road
                        and expected == _identity(selected.address)
                    )
                ):
                    precision = "building"
        if precision == "unresolved":
            return AddressResolution(
                query_text=normalized,
                precision="area" if candidates else "unresolved",
                ambiguous=bool(candidates),
                candidates=candidates,
                provider_version="common-elastic-v2",
            )
        return AddressResolution(
            query_text=normalized,
            standardized_address=selected.address,
            postal_code=selected.postal_code,
            latitude=selected.latitude,
            longitude=selected.longitude,
            precision=precision,
            confidence=0.99 if postal_query else 0.9,
            ambiguous=False,
            candidates=candidates,
            provider_version="common-elastic-v2",
        )

    @staticmethod
    def _candidate(item: Any) -> AddressCandidate | None:
        if not isinstance(item, dict):
            return None
        try:
            postal = str(item.get("POSTAL") or "").strip()
            return AddressCandidate(
                address=str(item.get("ADDRESS") or "").strip(),
                postal_code=postal if re.fullmatch(r"\d{6}", postal) else None,
                latitude=float(item["LATITUDE"]),
                longitude=float(item["LONGITUDE"]),
                block=str(item.get("BLK_NO") or "").strip() or None,
                road=str(item.get("ROAD_NAME") or "").strip() or None,
                building=str(item.get("BUILDING") or "").strip() or None,
            )
        except (KeyError, TypeError, ValueError):
            return None
