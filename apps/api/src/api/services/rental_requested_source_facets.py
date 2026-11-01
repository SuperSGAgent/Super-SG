"""Typed factual presentation purposes, never needs or execution permission."""
import re
from dataclasses import dataclass

from api.domain.rental_followthrough import owned_presentation_acts
from api.domain.rental_room_facets import AC, BED_CATEGORY


@dataclass(frozen=True)
class RequestedSourceFacet:
    feature: str
    request_quote: str


def requested_source_facets(message, *, task_state=None, include_rules=False):
    """Reuse current owned speech-act fences; only scope an existing read ledger.

    This grants neither a new read nor matching eligibility, preferences, route
    execution or a source quotation exemption. Facet evidence remains typed by
    the unchanged room/offer ledger, including unknown and conflicting scope.
    """
    if task_state is not None:
        purpose = task_state.purpose
        declared = tuple(dict.fromkeys(RequestedSourceFacet(feature, goal.quote)
            for goal in purpose.goals for feature in goal.requested_facets)) if purpose else ()
        if not include_rules or purpose is None:
            return declared
        # Presentation topics only, over already accepted current source acts.
        # This cannot authorize a read, infer a need or qualify a candidate.
        patterns = {
            'occupants': r'入住人数|单人入住|几个人|人数|\b(?:occupancy|occupants?|party size|single occupancy)\b',
            'occupant_gender': r'性别|女生|男生|\b(?:gender|female|male)\b',
            'tenant_qualification': r'国籍|族裔|入住资格|\b(?:nationality|ethnicity|eligibility)\b',
            'bedroom_arrangement': r'卧室安排|房间安排|\b(?:bedroom|room) arrangements?\b',
        }
        return tuple(dict.fromkeys((*declared, *(RequestedSourceFacet(feature, goal.quote)
            for goal in purpose.goals if goal.kind in {'source_inspection', 'owned_comparison', 'explanation'}
            for feature, pattern in patterns.items() if re.search(pattern, goal.quote, re.IGNORECASE)))))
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
