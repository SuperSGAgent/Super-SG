"""Typed factual presentation purposes, never needs or execution permission."""
import re
from dataclasses import dataclass

from api.domain.rental_followthrough import owned_presentation_acts
from api.domain.rental_room_facets import AC, BED_CATEGORY


@dataclass(frozen=True)
class RequestedSourceFacet:
    feature: str
    request_quote: str


def requested_source_facets(message, *, task_state=None):
    """Reuse current owned speech-act fences; only scope an existing read ledger.

    This grants neither a new read nor matching eligibility, preferences, route
    execution or a source quotation exemption. Facet evidence remains typed by
    the unchanged room/offer ledger, including unknown and conflicting scope.
    """
    if task_state is not None:
        purpose = task_state.purpose
        return tuple(dict.fromkeys(RequestedSourceFacet(feature, goal.quote)
            for goal in purpose.goals for feature in goal.requested_facets)) if purpose else ()
    patterns = {
        'air_conditioning': AC + r'|\bAC\b',
        'room_area_sqm': r'房间(?:面积|大小)|房間(?:面積|大小)|\broom\s+(?:area|size)\b',
        'bed_size': BED_CATEGORY.pattern + r'|床型|床的大小|\bbed\s+size\b',
        'fan': r'风扇|風扇|\bfans?\b',
        'window': r'窗(?:户|戶)?|\bwindows?\b',
        'private_bathroom': r'独(?:立|享)(?:卫生间|浴室|厕所)|\b(?:private bathroom|en[- ]suite)\b',
    }
    found = {}
    for act in owned_presentation_acts(message):
        for feature, pattern in patterns.items():
            if re.search(pattern, act.visible_text, re.IGNORECASE):
                found.setdefault(feature, RequestedSourceFacet(feature, act.quote))
    return tuple(found.values())
