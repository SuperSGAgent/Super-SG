"""Public reference candidates from native address fields, never property coordinates."""

import re
from dataclasses import dataclass

from api.domain.location_catalog import station_reference


@dataclass(frozen=True)
class ReferencePoint:
    query: str
    label: str
    basis: str
    source_field: str


def origin_reference_points(
    address: str | None, metadata: dict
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
    return tuple(points)
