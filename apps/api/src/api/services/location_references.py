"""Resolve an explicitly labelled MRT reference via existing precise lookup.

Different exits/platforms in one registered station complex are not a reason to
make the renter choose a building. Pick a reproducible station-building candidate,
then require the provider's unique precise resolution of that actual endpoint.
This policy is not valid for inferring property coordinates.
"""

from __future__ import annotations

import re

from api.domain.location_catalog import place_key, station_reference
from api.enrichment.domain import AddressResolution

REFERENCE_POLICY = "area-mrt-reference-v1"


class StationReferenceLookup:
    def __init__(self, provider, *, max_candidate_attempts=2):
        self.provider = provider
        self.max_candidate_attempts = min(2, max(1, max_candidate_attempts))

    def resolve(self, raw_text):
        ref = station_reference(raw_text)
        if ref is None:
            return self.provider.resolve(raw_text)
        result = self.provider.resolve(ref.query)
        unique = result.candidates[0] if len(result.candidates) == 1 else None
        if (
            self._trusted(result)
            and unique is not None
            and place_key(result.standardized_address or "")
            == place_key(unique.address)
            and place_key(re.sub(r"\([^)]*\)", "", unique.building or ""))
            == place_key(ref.query)
        ):
            return result.model_copy(update={"query_text": raw_text})
        expected = place_key(ref.query)
        candidates = [
            c
            for c in result.candidates
            if place_key(re.sub(r"\([^)]*\)", "", c.building or "")) == expected
        ]
        candidates.sort(
            key=lambda c: (
                not bool(c.postal_code),
                place_key(c.building or "") != expected,
                c.building or "",
                c.address,
            )
        )
        for candidate in candidates[:self.max_candidate_attempts]:
            precise = self.provider.resolve(candidate.address)
            if self._trusted(precise) and place_key(
                precise.standardized_address or ""
            ) == place_key(candidate.address):
                return precise.model_copy(update={"query_text": raw_text})
        return AddressResolution(
            query_text=raw_text,
            precision="unresolved",
            ambiguous=bool(candidates),
            candidates=candidates,
            provider=result.provider,
            provider_version=result.provider_version,
        )

    @staticmethod
    def _trusted(result: AddressResolution) -> bool:
        return (
            not result.ambiguous
            and result.latitude is not None
            and result.longitude is not None
            and bool(result.standardized_address)
            and result.precision in {"building", "postal"}
            and result.provider == "onemap"
            and result.provider_version == "common-elastic-v2"
        )


class DestinationReferenceLookup(StationReferenceLookup):
    """Only route endpoints use the reversible campus assumption, not place facts."""
    def resolve(self, raw_text):
        from api.domain.campus_references import campus_query
        # A conversational area qualifier is not part of a station/building
        # search name. Resolve only a registered/explicit reference, retaining
        # the user's literal report; never trim an arbitrary precise address.
        reference = re.sub(r"(?:附近|一带|一帶|周边|周邊|\s+nearby)\s*$", "", raw_text.strip(), flags=re.IGNORECASE).strip()
        if reference != raw_text.strip() and (station_reference(reference) or campus_query(reference)):
            return self.resolve(reference).model_copy(update={"query_text": raw_text})
        registered_query = campus_query(raw_text)
        if registered_query is not None:
            return self.provider.resolve(registered_query).model_copy(update={"query_text": raw_text})
        from api.services.dynamic_places import DynamicPlaceLookup
        return DynamicPlaceLookup(self.provider).resolve(raw_text)
