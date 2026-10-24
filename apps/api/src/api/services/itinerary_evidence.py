"""Bind actionable line/transfer claims to actual route observations, not places."""

import re
from datetime import UTC, datetime

from api.domain.preference_identity import state_identity

RAIL_NAMES = {
    "NS": ("NS", "南北线"),
    "EW": ("EW", "东西线"),
    "CC": ("CC", "环线"),
    "DT": ("DT", "滨海市区线"),
    "NE": ("NE", "东北线"),
    "TE": ("TE", "汤申—东海岸线", "汤申-东海岸线", "汤申东海岸线"),
}
DIRECTIVE = re.compile(
    r"(?:搭|乘|转|换)[^，。；\n]{0,28}(?:南北线|东西线|环线|滨海市区线|东北线|汤申.{0,3}东海岸线|\b(?:NS|EW|CC|DT|NE|TE)\b|\d{1,3}[A-Z]?\s*(?:号|路)?\s*(?:巴士|公交))"
    r"|\b(?:take|board|transfer|change)\b[^,;.\n]{0,50}\b(?:line|bus|mrt|train)\b"
    r"|(?:换乘|转乘)\s*[一二两三四五\d]+次"
    r"|(?:搭|乘|转)\s*\d{1,3}[A-Z]?(?![\d次分])"
    r"|(?<![A-Za-z])(?:NS|EW|CC|DT|NE|TE)(?![A-Za-z])[^，。;\n]{0,40}[→➝]",
    re.IGNORECASE,
)


def validate_itineraries(answer, tools, *, identity=None):
    identity = state_identity(tools.state) if identity is None else identity
    spans = []
    for ref in answer.itinerary_references:
        start = answer.reply.find(ref.text)
        if start < 0 or answer.reply.count(ref.text) != 1:
            raise ValueError("ANSWER.ITINERARY_REFERENCE_NOT_EXACT_SPAN")
        source = tools.observations.get(ref.source, {})
        if source.get("journey_input") and (
            tools.journey is None or source["journey_input"] != tools.journey.model_dump(mode="json")
        ):
            raise ValueError("ANSWER.ITINERARY_JOURNEY_CHANGED")
        route = source.get("route", {})
        if (
            not (source.get("verified_route") or source.get("measured_reference_route"))
            or ref.source not in answer.citations
        ):
            raise ValueError("ANSWER.ITINERARY_ROUTE_NOT_OBSERVED_OR_CITED")
        if source.get("context_identity", source.get("preference_identity")) != identity:
            raise ValueError("ANSWER.ITINERARY_CONTEXT_CHANGED")
        if not route.get("expires_at") or datetime.fromisoformat(
            route["expires_at"]
        ) <= datetime.now(UTC):
            raise ValueError("ANSWER.ITINERARY_OBSERVATION_EXPIRED")
        itineraries = route.get("itineraries", [])
        if ref.itinerary_index >= len(itineraries):
            raise ValueError("ANSWER.ITINERARY_NOT_RETURNED")
        itinerary = itineraries[ref.itinerary_index]
        legs = itinerary.get("legs", [])
        indices = ref.leg_indices or tuple(range(len(legs)))
        if not legs or any(i < 0 or i >= len(legs) for i in indices):
            raise ValueError("ANSWER.ITINERARY_LEG_NOT_RETURNED")
        codes = {str(legs[i].get("route_name") or "").casefold() for i in indices}
        for code, names in RAIL_NAMES.items():
            for name in names:
                pattern = (
                    r"(?<![A-Za-z])" + name + r"(?![A-Za-z])"
                    if name.isascii()
                    else re.escape(name)
                )
                if (
                    re.search(pattern, ref.text, re.IGNORECASE)
                    and code.casefold() not in codes
                ):
                    raise ValueError("ANSWER.ITINERARY_LINE_NOT_RETURNED")
        bus_claims = re.findall(
            r"(?<!\d)(\d{1,3}[A-Z]?)\s*(?:号|路)?\s*(?:巴士|公交)|\b(?:bus|巴士)\s*(\d{1,3}[A-Z]?)|(?:搭|乘|转)\s*(\d{1,3}[A-Z]?)(?![\d次分])",
            ref.text,
            re.IGNORECASE,
        )
        if any((a or b or c).casefold() not in codes for a, b, c in bus_claims):
            raise ValueError("ANSWER.ITINERARY_BUS_NOT_RETURNED")
        numerals = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5}
        for count in re.findall(r"(?:换乘|转乘)\s*([一二两三四五\d]+)次", ref.text):
            n = int(count) if count.isdigit() else numerals.get(count)
            if n != itinerary.get("transfers"):
                raise ValueError("ANSWER.ITINERARY_TRANSFERS_MISMATCH")
        spans.append((start, start + len(ref.text)))
    for claim in DIRECTIVE.finditer(answer.reply):
        if not any(a <= claim.start() and claim.end() <= b for a, b in spans):
            raise ValueError("ANSWER.UNSUPPORTED_ITINERARY_CLAIM")
