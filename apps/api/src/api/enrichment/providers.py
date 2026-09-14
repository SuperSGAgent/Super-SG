from __future__ import annotations

from typing import Any, Protocol

import httpx

from api.enrichment.domain import AddressCandidate, AddressResolution

ONEMAP_SEARCH_URL = "https://www.onemap.gov.sg/api/common/elastic/search"


class AddressProviderError(RuntimeError):
    code = "ENRICHMENT.ADDRESS_PROVIDER_UNAVAILABLE"


class AddressProvider(Protocol):
    def resolve(self, query: str) -> AddressResolution: ...


class OneMapAddressProvider:
    """Controlled OneMap client; callers cannot supply endpoints or URLs."""

    def __init__(self, *, timeout_seconds: float = 8.0) -> None:
        self.timeout_seconds = timeout_seconds

    def resolve(self, query: str) -> AddressResolution:
        normalized = query.strip()
        if not normalized or len(normalized) > 500:
            raise ValueError("address query must contain 1 to 500 characters")
        try:
            response = httpx.get(
                ONEMAP_SEARCH_URL,
                params={
                    "searchVal": normalized,
                    "returnGeom": "Y",
                    "getAddrDetails": "Y",
                    "pageNum": "1",
                },
                headers={"Accept": "application/json", "User-Agent": "Super-SG/1.0"},
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AddressProviderError(type(exc).__name__) from exc
        results = payload.get("results") if isinstance(payload, dict) else None
        parsed_candidates = [self._candidate(item) for item in (results or [])]
        parsed_candidates = [item for item in parsed_candidates if item is not None]
        candidates = parsed_candidates[:5]
        exact_postal = normalized.isdigit() and len(normalized) == 6
        exact = [item for item in parsed_candidates if item.postal_code == normalized]
        selected = exact[0] if exact_postal and len(exact) == 1 else None
        if (
            selected is None
            and any(character.isdigit() for character in normalized)
            and len(parsed_candidates) == 1
        ):
            selected = parsed_candidates[0]
        if selected is None:
            return AddressResolution(
                query_text=normalized,
                precision="unresolved" if not candidates else "area",
                ambiguous=bool(candidates),
                candidates=candidates,
            )
        precision = "postal" if exact_postal else self._precision(selected.address)
        return AddressResolution(
            query_text=normalized,
            standardized_address=selected.address,
            postal_code=selected.postal_code,
            latitude=selected.latitude,
            longitude=selected.longitude,
            precision=precision,
            confidence=0.99 if exact_postal else 0.9,
            ambiguous=False,
            candidates=candidates,
        )

    @staticmethod
    def _candidate(item: Any) -> AddressCandidate | None:
        if not isinstance(item, dict):
            return None
        try:
            address = str(item.get("ADDRESS") or "").strip()
            return AddressCandidate(
                address=address,
                postal_code=str(item.get("POSTAL") or "").strip() or None,
                latitude=float(item["LATITUDE"]),
                longitude=float(item["LONGITUDE"]),
            )
        except (KeyError, TypeError, ValueError):
            return None

    @staticmethod
    def _precision(address: str) -> str:
        upper = address.upper()
        if any(marker in upper for marker in ("BLK ", "#", "ROAD", "STREET", "AVENUE")):
            return "building"
        return "street"
