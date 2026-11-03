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
    'occupancy': r'住.{0,6}(?:几个人|人数|两个人)|两个人住|最多住|入住人数|独用|床位|\b(?:occupancy|occupants?|bedspace|per.bed)\b',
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
    occupancy_terms: tuple[AdvertisedTerm, ...] = ()


def source_question_topics(quote):
    """Existing finite presentation topics, never source or task authority."""
    return tuple(topic for topic, pattern in TOPICS.items()
        if re.search(pattern, quote, re.IGNORECASE))


def complete_source_content_response_topics(occurrence):
    """Closed material AND predicate coverage, not communication ownership.

    Called only after an existing source frame and original response occurrence
    are proven. Fee words cannot turn a word-definition/arithmetic request into
    a fee explanation. Unknown conjuncts stay pending, never silently omitted.
    """
    from api.domain.rental_followthrough import known_unknown_separation_quote
    response = occurrence.consequent.strip().rstrip('。.!！').strip()
    separation = re.fullmatch(r'(?:(?:请|請|请你|先|只)\s*)*'
        r'(?:区分|分开说明)(?:已经|已)(?:写明|说明)的(?:金额|内容)'
        r'(?:和|与|及)(?:通常)?(?:需要|需)(?:向(?:屋主|房东))?'
        r'(?:询问|确认)的(?:项目|部分|内容)', response)
    if not (separation or known_unknown_separation_quote(response)):
        return ()
    # This is a refusal-only semantic projection over the already proven
    # source-content condition, not a second source/current-act authority.
    content = re.fullmatch(r'\s*(?:(?:在)?(?:广告|廣告|原文|来源|來源|资料|資料|证据|證據)'
        r'(?:中|里|裡|内|內)?\s*)?'
        r'(?:出现|出現|提及|提到|写明|寫明|写有|寫有|(?:只)?(?:写了|寫了)|另列|列出)'
        r'(?P<objects>[^，,。；;.!！?？\n]+)\s*', occurrence.condition)
    if content is None:
        return ()
    atoms = re.split(r'\s*(?:、|和|与|及|或者|或)\s*', content['objects'].strip())
    if not atoms or any(not re.fullmatch(r'押金|清[洁理]费|电费|水费|水电(?:费)?', atom) for atom in atoms):
        return ()
    return tuple(dict.fromkeys(topic for atom in atoms for topic in source_question_topics(atom)))


def complete_source_question_projection(quote):
    """Closed coverage for the new source-explanation completion adapter.

    Topic keywords select useful presentation, not whole-question coverage.
    Only complete predicates whose semantics the existing occupancy/price
    renderer actually answers earn this proof. Unknown conjuncts, alternatives,
    restrictions and embedded questions fail closed, without affecting ordinary
    request binding, read authority or the legacy presentation topic extractor.
    """
    subject = r'(?:(?:它|广告(?:原文)?|这条广告|该广告)(?:的)?)?'
    party = r'(?:两|二|2)(?:个)?人'
    occupancy = (subject + r'(?:有没有|是否)(?:明确)?(?:接受|允许)'
        + party + r'住(?:在)?(?:同一间房|同一房间)')
    basis = r'(?:' + party + r'合计|两人总月租|单人价|每人价|床位价)'
    price = (subject + r'(?:(?:写出|写明|标明|列出)的)?(?:月租|报价)'
        + r'(?:是|是不是|是否是)' + basis + r'(?:还是' + basis + r')*')
    raw = quote.strip().rstrip('？?').strip()
    coordinator = r'(?:并且|而且|以及|且|和|与|及)'
    # A comma plus its coordinator is ONE separator, not an empty predicate.
    # Do not drop empty atoms: doubled/dangling separators stay unproven.
    atoms = re.split(r'\s*(?:[，,]\s*' + coordinator + r'?|' + coordinator + r')\s*', raw)
    topics = []
    for atom in atoms:
        if re.fullmatch(occupancy, atom):
            topics.append('occupancy')
        elif re.fullmatch(price, atom):
            topics.append('price_basis')
        else:
            return ()
    return tuple(dict.fromkeys(topics))


def requested_source_questions(task_state, *, request_quotes=None):
    purpose = getattr(task_state, 'purpose', None)
    # Presentation only over an accepted current source act. No whole-message
    # intent inference, source-ID selector, matching filter or tool admission.
    quotes = (tuple(goal.quote for goal in getattr(purpose, 'goals', ())
        if goal.kind == 'source_inspection') if request_quotes is None else request_quotes)
    topics = tuple(dict.fromkeys(topic for quote in quotes for topic in source_question_topics(quote)))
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


def source_question_material(row, topics, *, decision=None):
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
    from api.domain.rental_claim_projection import project_rental_claims
    from api.domain.rental_decision import RentalDecision, source_condition_matches
    # Canonical occupancy conditions already own room/occurrence scope. Keep
    # their literal wording (including limits beyond the supported price party
    # sizes), not a second numeric parser or normalized max convenience field.
    sources = dict(_fields(row))
    limits = tuple(term for term in project_rental_claims(row, decision).terms
        if term.topic == 'occupants' and term.scope == 'selected_room'
        and any(match.span() == term.span for match in source_condition_matches(
            re.escape(term.quote), sources.get(term.field, '')))) if isinstance(decision, RentalDecision) else ()
    return tuple(SourceQuestionMaterial(topic,
        prices=proofs, room_scope_resolved=coherent, occupancy_terms=limits) if topic in {'price_basis', 'occupancy'}
        else SourceQuestionMaterial(topic, terms=_source_terms(row, topic)) for topic in topics)
