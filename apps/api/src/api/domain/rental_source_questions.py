"""Source-local question material; never preferences, suitability or fee totals."""
import re
from dataclasses import dataclass

from api.domain.rental_claim_projection import AdvertisedTerm
from api.domain.rental_price_evidence import (
    SourceMonthlyPriceProof,
    compatible_monthly_price_proofs,
)

TOPICS = {
    'price_basis': r'报价|月租|单人价|床位价|\b(?:rent|price|pricing|per.person|per.bed)\b',
    'deposit': r'押金|\bdeposit\b',
    'cleaning_fee': r'清[洁理]费|\bcleaning(?:\s+fee)?\b',
    'electricity': r'电费|水电|\b(?:electricity|electric|utilities)\b',
    'water': r'水费|水电|\b(?:water|utilities)\b',
}


@dataclass(frozen=True)
class SourceQuestionMaterial:
    topic: str
    terms: tuple[AdvertisedTerm, ...] = ()
    prices: tuple[SourceMonthlyPriceProof, ...] = ()
    room_scope_resolved: bool = False


def source_question_topics(quote):
    """Existing finite presentation topics, never source or task authority."""
    return tuple(topic for topic, pattern in TOPICS.items()
        if re.search(pattern, quote, re.IGNORECASE))


def requested_source_questions(task_state):
    purpose = getattr(task_state, 'purpose', None)
    # Presentation only over an accepted current source act. No whole-message
    # intent inference, source-ID selector, matching filter or tool admission.
    topics = tuple(dict.fromkeys(topic for goal in getattr(purpose, 'goals', ())
        if goal.kind == 'source_inspection'
        for topic in source_question_topics(goal.quote)))
    # Full text is shared context, not an open-ended refund classifier or an
    # inferred association of a condition with a particular fee or room.
    return (*topics, 'source_context') if topics else topics


def _fields(row):
    for field in ('title', 'description'):
        yield field, getattr(row, field, '') or ''
    for tag in getattr(getattr(row, 'advisor_evidence', None), 'source_tags', ()):
        yield tag.field, tag.quote


def _source_terms(row, topic):
    return tuple(AdvertisedTerm(topic, raw, field,
        f'observation:{row.observation_id}:{field}', (0, len(raw)), 'unresolved_offer')
        for field, raw in _fields(row) if raw and (topic == 'source_context'
            or re.search(TOPICS[topic], raw, re.IGNORECASE)))


def source_question_material(row, topics):
    if topics:
        topics = tuple(dict.fromkeys((*topics, 'source_context')))
    facts = getattr(row, 'advisor_evidence', None)
    proofs = compatible_monthly_price_proofs(row, occupants=None)
    rooms = {p.room for p in proofs}
    raw = '\n'.join(value for _, value in _fields(row))
    coherent = bool(proofs and len(rooms) == 1 and None not in rooms
        and rooms != {'studio'} and getattr(facts, 'privacy', None) == 'private_room'
        and not facts.multiple_addresses and not facts.privacy_conflict
        and not re.search(r'床位|每人|每床|\b(?:per\s+(?:person|bed)|bed\s*space)\b', raw, re.IGNORECASE))
    return tuple(SourceQuestionMaterial(topic,
        prices=proofs, room_scope_resolved=coherent) if topic == 'price_basis'
        else SourceQuestionMaterial(topic, terms=_source_terms(row, topic)) for topic in topics)
