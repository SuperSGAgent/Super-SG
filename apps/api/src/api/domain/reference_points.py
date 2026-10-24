"""Public reference candidates from native address fields, never property coordinates."""

import re
from dataclasses import dataclass
from functools import lru_cache

from api.domain.location_catalog import AREA_CATALOG, station_reference


@dataclass(frozen=True)
class ReferencePoint:
    query: str
    label: str
    basis: str
    source_field: str


@lru_cache(maxsize=1)
def station_patterns():
    """Same literal/boundary rules, compiled once for this immutable catalog."""
    patterns = []
    for area in AREA_CATALOG:
        if not area.station_name:
            continue
        for alias in (*area.aliases, area.station_name):
            latin = bool(re.fullmatch(r"[A-Za-z -]+", alias))
            boundary = r"(?<![A-Za-z])" if latin else ""
            suffix = r"\s*(?:MRT(?:\s+Station)?|地铁站|地鐵站|站)"
            patterns.append((re.compile(boundary + re.escape(alias) + suffix, re.IGNORECASE), area))
    return tuple(patterns)


def origin_reference_points(
    address: str | None, metadata: dict, *, title: str | None = None, description: str | None = None
) -> tuple[ReferencePoint, ...]:
    details = metadata.get("source_details") or {}
    evidence = metadata.get("source_evidence") or {}
    values = [
        (details.get("address"), "source_details.address"),
        (evidence.get("address"), "source_evidence.address"),
        (details.get("mrt"), "source_details.mrt"),
        (address, "normalized_address"),
    ]
    points = []
    seen = set()
    for text, field in values:
        if not isinstance(text, str) or not text.strip():
            continue
        # Only a source-labelled address with a postal/street identifier is an
        # address reference. Marketing prose is intentionally never inspected.
        if text not in seen and field.endswith(".address") and (
            re.search(r"(?<!\d)\d{6}(?!\d)", text)
            or re.match(r"^\s*\d+[A-Za-z]?\s+[A-Za-z]", text)
        ):
            points.append(ReferencePoint(text, text, "advertised_address", field))
            seen.add(text)
        for part in re.split(r"[,，/、;；()（）\n]", text):
            ref = station_reference(part.strip())
            if ref and ref.query not in seen:
                points.append(
                    ReferencePoint(
                        part.strip(),
                        ref.area.station_name.title() + " MRT",
                        "advertised_station"
                        if field == "source_details.mrt"
                        else "area_station",
                        field,
                    )
                )
                seen.add(ref.query)
    # Source prose is not itself an address. Admit only bounded explicit station
    # spans, not schools, roads, arbitrary neighbourhood substrings or contacts.
    for text, field in ((title, "title"), (description, "description")):
        if not isinstance(text, str):
            continue
        matches = []
        for pattern, area in station_patterns():
            for match in pattern.finditer(text):
                if re.search(r"不近|不靠近|远离|not near|far from", text[max(0, match.start()-12):match.start()], re.IGNORECASE):
                    continue
                matches.append((match.start(), match.group(), area))
        for _, span, area in sorted(matches, key=lambda m: m[0]):
            ref = station_reference(area.aliases[0])
            if ref.query not in seen:
                points.append(ReferencePoint(span, area.station_name.title() + " MRT", "advertised_station", field))
                seen.add(ref.query)
    return tuple(points)
