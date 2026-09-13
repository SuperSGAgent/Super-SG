from __future__ import annotations

from typing import Any

AUDITED_FIELDS = (
    "availability_text",
    "max_occupants",
    "property_type",
    "furnishing",
    "source_details",
)


def _fact_source(payload: dict[str, Any], field: str) -> str:
    source_details = payload.get("source_details")
    if not isinstance(source_details, dict):
        return ""
    fact_evidence = source_details.get("fact_evidence")
    if not isinstance(fact_evidence, dict):
        return ""
    evidence = fact_evidence.get(field)
    return str(evidence.get("source") or "") if isinstance(evidence, dict) else ""


def preserve_non_text_inferences(
    previous: dict[str, Any], reparsed: dict[str, Any]
) -> dict[str, Any]:
    """Keep facts that a raw-HTML-only audit cannot reproduce.

    Official address lookups and photo inference are separate evidence channels.
    A parser dry-run must not report their absence as a removal.
    """

    result = dict(reparsed)
    result_details = dict(result.get("source_details") or {})
    result_facts = dict(result_details.get("fact_evidence") or {})
    previous_details = previous.get("source_details")
    previous_facts = (
        previous_details.get("fact_evidence")
        if isinstance(previous_details, dict)
        else {}
    )
    for field in ("property_type", "furnishing"):
        source = _fact_source(previous, field)
        if source == "official_lookup" or source == "photo_inference" or source.startswith(
            ("data.gov.sg:", "listing_photos:")
        ):
            result[field] = previous.get(field)
            if isinstance(previous_facts, dict) and field in previous_facts:
                result_facts[field] = previous_facts[field]
            result_details[field] = previous.get(field)
    result_details["fact_evidence"] = result_facts
    result["source_details"] = result_details
    return result


def evidence_diff(
    previous: dict[str, Any], reparsed: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    candidate = preserve_non_text_inferences(previous, reparsed)
    return {
        field: {"before": previous.get(field), "after": candidate.get(field)}
        for field in AUDITED_FIELDS
        if previous.get(field) != candidate.get(field)
    }
