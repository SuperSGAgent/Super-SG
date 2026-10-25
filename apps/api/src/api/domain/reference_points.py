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
    advertised_access_minutes: float | None = None
    source_quote: str | None = None


def reachable_destination(prefix):
    """A ride-to destination in an advert is not a nearby departure station."""
    return bool(re.search(
        r"(?:\d+|[一二两三四五六七八九十]+)\s*(?:个)?\s*"
        r"(?:地铁站|站地铁|mrt\s*(?:stations?|stops?)|bus\s*stops?|stops?)"
        r".{0,16}(?:可到|到达|就到|到|\bto\b)\s*$",
        prefix, re.IGNORECASE))


def advertised_access(prefix):
    # An advertised approach estimate is not a measured walking leg.
    match = re.search(r"(\d{1,2})\s*(?:分钟|minutes?|mins?)\s*(?:步行|walk(?:ing)?)?\s*(?:到|至|to|from)?[^\d。;；\n]{0,18}$", prefix, re.IGNORECASE)
    if not match or re.search(r"巴士|公交|地铁|bus|train|drive", match.group(), re.IGNORECASE):
        return None
    return float(match.group(1))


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
            query = f"{area.station_name} MRT STATION"
            if query not in seen:
                points.append(ReferencePoint(span, area.station_name.title() + " MRT", "advertised_station", field))
                seen.add(query)
    # Revisit prose with role and access context, including station lists sharing
    # one MRT suffix. Keep exact source quotes; no geocoding or nearest inference.
    by_query = {p.query: p for p in points}
    for text, field in ((title, "title"), (description, "description")):
        if not isinstance(text, str):
            continue
        mentions = []
        for pattern, area in station_patterns():
            for match in pattern.finditer(text):
                mentions.append((match.start(), match.group(), area))
        groups = re.finditer(r"(?:[(（]|\d+\s*(?:minutes?|mins?|分钟)\s*(?:步行)?\s*(?:到|至|to)?\s*)([^。；;\n()（）]{1,120}?(?:MRT|地铁站))", text, re.IGNORECASE)
        for group in groups:
            for part in re.finditer(r"[^,/，、&]+", group.group(1)):
                ref = station_reference(part.group().strip())
                if ref:
                    mentions.append((group.start(1) + part.start(), part.group().strip(), ref.area))
        for start, span, area in mentions:
            prefix = text[max(0, start - 70):start]
            # An explicit provider-resolvable station may be outside the local
            # alias catalog. Keep its already parsed identity, do not look up its
            # bare name a second time and assume a reference exists.
            query = f"{area.station_name} MRT STATION"
            if reachable_destination(prefix) or re.search(r"不近|不靠近|远离|not near|far from", prefix[-12:], re.IGNORECASE):
                by_query = {q: p for q, p in by_query.items()
                            if not (p.source_field == field and p.label == area.station_name.title() + " MRT")}
                continue
            access = advertised_access(prefix)
            old_key = next((q for q, p in by_query.items() if p.label == area.station_name.title() + " MRT"), None)
            old = by_query.get(old_key)
            if old and old.basis == "advertised_address":
                continue
            if old is None or old.basis == "area_station" or (access is not None and old.advertised_access_minutes is None):
                if old_key is not None:
                    del by_query[old_key]
                by_query[query] = ReferencePoint(span, area.station_name.title() + " MRT", "advertised_station", field,
                    access, text[max(0, start - 45):start + len(span)])
    return tuple(sorted(by_query.values(), key=lambda p: (
        p.basis != "advertised_address", p.basis == "area_station",
        p.advertised_access_minutes is None, p.advertised_access_minutes or 0)))
