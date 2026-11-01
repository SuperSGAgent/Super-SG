"""Existing accepted literal amenities -> same-source qualification, not ranking bonuses."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from api.domain.rental_room_facets import room_comparison_facets

AC = r'空调|冷气|air[ -]?con(?:dition(?:ing|ed|er)?)?|a/c'
WINDOW = r'有窗(?:户)?|带窗|窗户|windows?'


@dataclass(frozen=True)
class AmenityRequirement:
    feature: str
    desired: bool = True


@dataclass(frozen=True)
class AmenityAssessment:
    feature: str
    outcome: str
    field: str
    quote: str
    span: tuple[int, int] | None
    reference: str
    hard: bool


def amenity_requirements(value):
    """Parse only bounded supported atoms; never discard unexplained conjunctions."""
    text = str(value).strip()
    ac = re.search(AC, text, re.IGNORECASE)
    window = re.search(WINDOW, text, re.IGNORECASE)
    if not ac and not window:
        return (AmenityRequirement('unsupported_amenity_component'),) if text else ()
    if re.search(r'不(?:需要|要求|必|用)|无所谓|不是必须|not required|no need|optional', text, re.IGNORECASE):
        # A positively desired optional facility remains a soft preference, but
        # the validation layer will never let this wording acquire hard force.
        pass
    features = []
    if ac:
        features.append(AmenityRequirement('air_conditioning'))
        if any(hours == Decimal(24) for _,hours in aircon_usage_mentions(text)):
            features.append(AmenityRequirement('aircon_24_hour_use'))
    if window:
        features.append(AmenityRequirement('window'))
    remainder = re.sub(rf'(?:{AC})|(?:{WINDOW})', '', text, flags=re.IGNORECASE)
    remainder = re.sub(r'卧室|房间|房內|房内|自己|独享|必须|一定|需要|要求|有|带|配|的|和|及|并且|并|而且|允许|可|使用|全天|24\s*(?:小时|hours?|hrs?)|比较好|更好|最好|希望|加分|但|不是|不|强求|作为|硬性|条件|必须|room|bedroom|must|have|with|need|required|and|use|allow|prefer|a|the|in|my|own|not|mandatory|optional', '', remainder, flags=re.IGNORECASE)
    remainder = re.sub(r'[\s，,。.;；:：!！()（）]+', '', remainder)
    if remainder:
        features.append(AmenityRequirement('unsupported_amenity_component'))
    return tuple(features)


def _offer_room(row, state):
    from api.domain.preferences import PreferenceField as F
    from api.domain.rental_price_evidence import compatible_monthly_price_proofs
    party = next((p.value for p in state.values if p.field == F.HOUSEHOLD_OCCUPANTS), None)
    proofs = compatible_monthly_price_proofs(row, occupants=party, amount=getattr(row, 'monthly_rent_sgd', None)) if party else ()
    scopes = {proof.room for proof in proofs}
    return next(iter(scopes)) if len(scopes) == 1 else None


def _usage_assessment(row, presence):
    """Only same-room current source clauses adjacent to installed AC proof."""
    claims = []
    for evidence in presence.evidence:
        if evidence.scope != 'selected_room':
            continue
        source = getattr(row, evidence.field, '') or ''
        # Source field and room scope are retained; never cross a new-room or
        # strong sentence boundary to borrow another offer's usage allowance.
        end = evidence.span[1]
        adjacent = re.match(r'\s*[，,]?([^。；;\n]*)', source[end:])
        stop = end + (adjacent.end() if adjacent else 0)
        text = source[evidence.span[0]:stop]
        other_room = re.search(r'小房|普通房|主人房|客厅|厨房|common room|master room|living room', source[end:stop], re.IGNORECASE)
        if other_room:
            text = source[evidence.span[0]:end+other_room.start()]
        if re.search(r'以后|未来|计划|可商量|或许|if|may install|will install', text, re.IGNORECASE):
            continue
        for match,hours in aircon_usage_mentions(text):
            if re.search(r'不(?:能|许|允许|可)|not|no', text[max(0, match.start()-10):match.start()], re.IGNORECASE):
                hours = Decimal(0)
            if 0 <= hours <= 24:
                span = (evidence.span[0]+match.start(), evidence.span[0]+match.end())
                claims.append((hours, evidence.field, source[slice(*span)], span))
    values = {claim[0] for claim in claims}
    if len(values) != 1:
        return 'needs_source', 'description', '', None
    hours, field, quote, span = claims[0]
    return ('pass' if hours == 24 else 'conflict'), field, quote, span


def assess_accepted_amenities(row, state):
    from api.domain.preferences import PreferenceField as F
    pref = next((p for p in state.values if p.field == F.AMENITIES), None)
    if pref is None:
        return ()
    requirements = amenity_requirements(pref.value)
    if not requirements:
        return ()
    from types import SimpleNamespace
    comparison_row = row if hasattr(row, 'private_bathroom') else SimpleNamespace(
        title=getattr(row, 'title', ''), description=getattr(row, 'description', ''),
        observation_id=row.observation_id, advisor_evidence=getattr(row, 'advisor_evidence', None), private_bathroom=None)
    facets = {f.feature: f for f in room_comparison_facets(comparison_row, offer_room=_offer_room(row, state))}
    result = []
    for requirement in requirements:
        feature = requirement.feature
        facet = facets.get(feature)
        if feature == 'aircon_24_hour_use':
            presence = facets['air_conditioning']
            outcome, field, quote, span = _usage_assessment(row, presence) if presence.status == 'present' else ('needs_source', 'description', '', None)
        elif facet is None:
            outcome, field, quote, span = 'needs_source', 'amenities', '', None
        else:
            outcome = 'pass' if facet.status == 'present' else 'conflict' if facet.status == 'absent' else 'needs_source'
            evidence = next((e for e in facet.evidence if e.scope == 'selected_room'), None)
            field, quote, span = (evidence.field, evidence.quote, evidence.span) if evidence else ('description', '', None)
        result.append(AmenityAssessment(feature, outcome, field, quote, span,
            f'observation:{row.observation_id}:{field}', pref.strength == 'hard'))
    return tuple(result)


@dataclass(frozen=True)
class AmenityValueAtom:
    kind: str
    value: str
    span: tuple[int, int]
    quote: str


@dataclass(frozen=True)
class AmenityGrounding:
    value_atom: AmenityValueAtom
    source_span: tuple[int, int]
    source_quote: str


_AMENITY_GRAMMAR = re.compile(
    r'^\s*能有|就好\s*[。.!！]?\s*$|'
    r'(?:会)?更喜欢|'
    r'卧室|房间|房內|房内|自己|独享|必须|一定|需要|要求|有|带|配|的|和|及|并且|并|而且|允许|可|使用|比较好|更好|最好|希望|加分|但|不是|不|强求|作为|硬性|条件|'
    r'\b(?:I|we|room|bedroom|must|have|with|need|required|and|use|allow|prefer|preferably|a|the|in|my|our|own|not|mandatory|optional)\b', re.IGNORECASE)
_AMENITY_NEGATION = re.compile(
    r'不(?:需要|要求|用|想要)|不要|无所谓|没(?:有)?(?:空调|冷气)也(?:行|可以)|'
    r'\b(?:no need|do not need|don.t need|do not want|don.t want)\b|without .*fine|'
    rf'(?:没(?:有)?|无|不(?:能|许|允许|可以)?有|不带)\s*(?:{AC}|{WINDOW})|'
    r'不(?:允许|能|可以|可|得|许)\s*(?:全天|\d+\s*(?:小时|hours?|hrs?))', re.IGNORECASE)


_USAGE_HOURS = re.compile(r'全天(?:\s*24\s*(?:小时|hours?|hrs?))?|round.the.clock|(?P<hours>\d+(?:\.\d+)?)\s*(?:小时|hours?|hrs?)', re.IGNORECASE)
_USAGE_SYNTAX = re.compile(r'晚上|白天|夜里|夜间|睡觉|正常|每天|连续|只能|仅能|只|仅|最多|限|能|已安装|安装|装有|配有|开|我(?:们)?|他|她|\b(?:only|night|day|daily|installed|equipped|he|she)\b',re.IGNORECASE)


def _usage_subject_residue(text):
    masked = re.sub(AC,'',text,flags=re.IGNORECASE)
    masked = _USAGE_HOURS.sub('',masked)
    masked = _AMENITY_GRAMMAR.sub('',masked)
    masked = _USAGE_SYNTAX.sub('',masked)
    return re.sub(r'[\s，,。；;:：()（）]+','',masked)


def aircon_usage_mentions(text):
    """Hours for this explicit device or a unique immediately continuous ellipsis."""
    clauses=tuple(re.finditer(r'[^，,。；;！!\n]+',text))
    for match in _USAGE_HOURS.finditer(text):
        index=next((i for i,c in enumerate(clauses) if c.start()<=match.start()<c.end()),None)
        if index is None:
            continue
        clause=clauses[index]
        prefix=text[clause.start():match.start()]
        local_device=bool(re.search(AC,clause.group(),re.IGNORECASE))
        previous=clauses[index-1] if index else None
        continuous=(previous is not None and not re.search(r'[。；;！!\n]',text[previous.end():clause.start()])
            and bool(re.search(AC,previous.group(),re.IGNORECASE))
            and not _usage_subject_residue(previous.group()))
        use=bool(re.search(r'使用|允许|开|\b(?:use|on|allow|operate)\b',clause.group(),re.IGNORECASE))
        if _usage_subject_residue(prefix) or not (local_device or continuous and use):
            continue
        hours=Decimal(match['hours']) if match['hours'] else Decimal(24)
        yield match,hours


def amenity_value_atoms(text):
    """Supported semantic aliases plus bounded opaque atoms with exact offsets.

    Masking uses separators, not concatenation: adjacent nouns cannot synthesize
    a new opaque token. Unknown phrases retain their internal spaces/boundaries.
    """
    atoms, masked = [], list(text)
    def record(kind, value, start, end):
        atoms.append(AmenityValueAtom(kind, value, (start, end), text[start:end]))
        masked[start:end] = '\0'*(end-start)
    for kind, pattern in (('facility', AC), ('facility_window', WINDOW)):
        for match in re.finditer(pattern, text, re.IGNORECASE):
            record(kind, 'air_conditioning' if kind == 'facility' else 'window', *match.span())
    # The same device-subject parser qualifies both requested and advertised
    # usage; another equipment subject cannot donate AC hours.
    for match,hours in aircon_usage_mentions(text):
        record('use_hours',str(hours.normalize()),*match.span())
    remaining = ''.join(masked)
    for match in _AMENITY_GRAMMAR.finditer(remaining):
        masked[match.start():match.end()]='\0'*(match.end()-match.start())
    for match in re.finditer(r'[^\0、，,。.;；:：!！?？()（）]+',''.join(masked)):
        quote = match.group().strip()
        if quote:
            start=match.start()+len(match.group())-len(match.group().lstrip())
            record('opaque',quote.casefold(),start,start+len(quote))
    return tuple(sorted(atoms,key=lambda atom:atom.span))


def amenity_atom_semantic_segment(source, left, right, start, end):
    """Local polarity only; ownership must still inspect the complete clause."""
    boundaries = tuple(re.finditer(r'但是|但|不过|然而|\b(?:but|however|whereas)\b', source[left:right], re.IGNORECASE))
    segment_left, segment_right = left, right
    for boundary in boundaries:
        boundary_start, boundary_end = left + boundary.start(), left + boundary.end()
        if boundary_end <= start:
            segment_left = boundary_end
        # A trailing ellipsis such as 'but not mandatory' still qualifies
        # this facility; only an independently named object changes scope.
        elif boundary_start >= end and amenity_value_atoms(source[boundary_end:right]):
            segment_right = boundary_start
            break
    return source[segment_left:segment_right]


def ground_accepted_amenity_value(op, index, source):
    """Every enforced value atom is covered by the selected actual owned quote."""
    from api.domain.preferences import PreferencePatchError
    from api.domain.renter_actor import renter_assertion
    from api.domain.requirement_semantics import assertion_modality
    proposed = amenity_value_atoms(str(op.value))
    quoted = amenity_value_atoms(op.evidence_text)
    def fail():
        raise PreferencePatchError('room amenity value needs complete actual owned quoted evidence',
            path=f'patch.operations.{index}.evidence_text', reason='amenity_evidence_mismatch', field=op.field)
    if not proposed:
        fail()
    for occurrence in re.finditer(re.escape(op.evidence_text),source):
        proofs=[]
        for wanted in proposed:
            found=None
            for candidate in quoted:
                if (candidate.kind,candidate.value)!=(wanted.kind,wanted.value):
                    continue
                start,end=occurrence.start()+candidate.span[0],occurrence.start()+candidate.span[1]
                left=max(source.rfind(p,0,start) for p in '，,。；;！!\n')+1
                tails=[i for p in '，,。；;！!\n' if (i:=source.find(p,end))>=0]
                right=min(tails) if tails else len(source)
                if renter_assertion(source,left,right) is None:
                    continue
                semantic_segment = amenity_atom_semantic_segment(source, left, right, start, end)
                if _AMENITY_NEGATION.search(semantic_segment):
                    continue
                modality=assertion_modality(semantic_segment)
                if op.strength=='hard' and (modality.soft_spans or modality.negated_obligation_spans):
                    continue
                if op.strength=='soft' and modality.hard_spans and not modality.negated_obligation_spans:
                    continue
                found=AmenityGrounding(wanted,(start,end),source[start:end])
                break
            if found is None:
                break
            proofs.append(found)
        if len(proofs)==len(proposed):
            return tuple(proofs)
    fail()


def validate_accepted_amenity_evidence(op,index,source):
    """Shared stage, save and recovery guard; never gated on a known facility."""
    ground_accepted_amenity_value(op,index,source)
