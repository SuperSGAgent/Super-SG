"""Typed renter predicates and original-occurrence proof, never property facts.

Lexical topics and operators compose here; no complete user sentence is a
recognition template. The writer and user-choice projection consume the same
owned proofs. Syntax alone grants neither an actor nor an update.
"""
import re
from dataclasses import dataclass
from itertools import pairwise

BATH = 'private_bathroom.required'
LANDLORD = 'landlord_resident.accepted'
UTILITIES = 'utilities_included.required'
FIELDS = frozenset({BATH, LANDLORD, UTILITIES})
_NEGATIVE_COPULAS = frozenset({'不是', '并不是', '并非', '不再是'})


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class RoomPredicate:
    field: str
    value: bool | None
    operation: str
    span: tuple[int, int]
    relation: str = 'signed_feature'
    negated_obligation_spans: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class RoomBooleanProof:
    field: str
    value: bool | None
    operation: str
    span: tuple[int, int]
    predicate_span: tuple[int, int]
    actor: str
    assertion_span: tuple[int, int]
    relation: str = 'signed_feature'


# Topics consume their internal prepositions before conjunction tokenization.
# Thus 和屋主同住 is one typed complement, not a split at every 和/与.
_LEXICON = (
    ('landlord_options', r'(?:屋主|房东)住不住'),
    ('landlord', r'(?:与|跟|和)?(?:屋主|房东)(?:同住|一起住|住(?:在)?(?:家里|屋内|屋里|房内|同一套房(?:子)?里)?)|(?:屋主|房东)在(?:家里|屋内|屋里|房内)(?:一起住|同住)|(?:家里|屋内|房内)有(?:屋主|房东)|(?:live|living|stay|staying) with (?:(?:the|an?) )?(?:landlord|owner)'),
    ('shared_bath', r'(?:共用|共享|公用)(?:浴室|卫生间|卫浴)|(?:浴室|卫生间|卫浴)(?:共用|共享|公用)|(?:share|sharing)(?: a| the)? bathroom|(?:a |the )?shared bathroom'),
    ('private_bath', r'独立(?:卫生间|卫浴|浴室)|独享浴室|独用浴室|私人浴室|独卫|(?:a |an )?(?:private bathroom|en[ -]?suite(?: bathroom)?)'),
    ('included', r'(?:包含|包括|包|含)(?:水电(?:费|网)?|杂费)|(?:utilities|utility bills|bills)(?: are)? included'),
    ('bathroom', r'浴室|卫生间|卫浴|bathroom'),
    ('utilities', r'水电(?:费|网)?|杂费|网络(?:费)?|网费|电费|utilities|utility bills|bills'),
    ('inclusion', r'包含|包括|包|含|included'),
    ('rent_container', r'(?:在)?(?:租金|房租)(?:里|中|内)'),
    ('exclusive', r'只给|仅给|只供|仅供'),
    ('use', r'使用|用'),
    ('membership', r'列为|视为|当作|算作|作为'),
    ('condition', r'条件|需求|禁令'),
    ('copula', r'是'),
    ('negation', r'并不是|不再是|并非|并不|不是|不'),
    ('refuse', r'不能接受|不接受|绝不|决不|不能|不想|不要|(?:do not|don\x27t) (?:accept|want)'),
    ('not_required', r'不再要求|不要求|不需要|不必|无需|无须|不用强求|(?:do not|don\x27t) (?:need|require)'),
    ('optional', r'不是(?:硬性要求|硬条件|硬要求|必须)|不强求|不作要求|不做要求|可有可无|无所谓|not (?:required|mandatory|essential)|optional'),
    ('accept', r'不介意|接受|(?:am|are) (?:okay|fine) with'),
    ('separate', r'另外计费|另(?:外)?(?:算|计|列|看)|分开(?:算|看|列)|(?:can be )?billed separately'),
    ('either', r'包不包|含不含|with or without|included or not'),
    ('okay', r'都可以|都行|均可|也行|就行|没关系|行|either is fine|(?:is|are) fine|acceptable'),
    ('clear', r'清除|清掉|取消|删除|删掉|移除|不再保留|clear|remove|cancel'),
    ('prefer', r'最好|希望|优先|更好|有更好|(?:当然)?方便|加分(?:项)?|prefer(?:ably)?|bonus'),
    ('require', r'必须|只接受|需要|要求|想要|要|must have|need|require'),
    ('can', r'可以|能|可|can'),
    ('self', r'我本人|我自己|我们|本人|我|I\b|we\b'),
    ('filler', r'现在|目前|平时|入住时|也|有|带|的|把|之前|以前|这个|这(?:一)?项|限制|一定|等|确认|选择|先|请|只|[，,]|a\b|an\b'),
    ('contrast', r'但是|不过|但|but\b'),
    ('join', r'、|以及|并且|而且|和|与|及|and\b'),
)
_TOKENS = tuple((kind, re.compile(pattern, re.IGNORECASE)) for kind, pattern in _LEXICON)
_TOPIC = {'landlord': LANDLORD, 'shared_bath': BATH,
          'landlord_options': LANDLORD, 'bathroom': BATH,
          'private_bath': BATH, 'included': UTILITIES, 'utilities': UTILITIES}


@dataclass(frozen=True)
class OptionalRequirementOperand:
    field: str
    span: tuple[int, int]
    operator_span: tuple[int, int]


def optional_requirement_operands(text):
    """One negative need operator over a fully covered literal topic list.

    This is syntax, not actor authority or a delta. Positive alternatives do
    not distribute, and unknown operands cannot be clipped out of the list.
    The original complete operator/list span accompanies every false value.
    """
    private_bath = next(pattern for kind, pattern in _LEXICON if kind == 'private_bath')
    topics = ((BATH, re.compile(private_bath, re.IGNORECASE)),
        ('cooking.required', re.compile(r'做饭|煮饭|开火|开伙|小煮|简单煮|厨房|cooking|kitchen', re.IGNORECASE)))
    low = len(text) - len(text.lstrip())
    stripped = text.strip()
    subject = re.match(r'(?:(?:我们|我|本人)\s*)?(?:(?:现在|目前|入住时|也|都)\s*)*', stripped)
    beginning = subject.end()
    body = stripped[beginning:]
    prefix = re.match(r'不需要|不要求|不必|无需|无须|不用强求|(?:do not|don\x27t) (?:need|require)\s+', body, re.IGNORECASE)
    suffix = re.search(r'(?:都|均)?(?:不是必须|不是硬性要求|不强求|可有可无|无所谓)|\s+(?:is|are) (?:optional|not required)$', body, re.IGNORECASE)
    if prefix is not None:
        operand_text = body[prefix.end():]
        operator = (low + beginning, low + beginning + prefix.end())
    elif suffix is not None and suffix.end() == len(body):
        operand_text = body[:suffix.start()]
        operator = (low + beginning + suffix.start(), low + beginning + suffix.end())
    else:
        return ()
    fields, pos = [], 0
    while pos < len(operand_text):
        while pos < len(operand_text) and operand_text[pos].isspace():
            pos += 1
        matched = [(match.end(), field) for field, pattern in topics
            if (match := pattern.match(operand_text, pos)) is not None]
        if not matched:
            return ()
        pos, field = max(matched)
        fields.append(field)
        if not operand_text[pos:].strip():
            break
        join = re.match(r'\s*(?:以及|或者|和|与|及|或|、|and\b|or\b)\s*', operand_text[pos:], re.IGNORECASE)
        if join is None or pos + join.end() == len(operand_text):
            return ()
        pos += join.end()
    if not fields:
        return ()
    return tuple(OptionalRequirementOperand(field, (low, low + len(stripped)), operator)
        for field in dict.fromkeys(fields))


@dataclass(frozen=True)
class RoomRelation:
    """A typed subject/complement relation, independent of its modal operator."""
    name: str
    field: str
    topic: Token
    negative_requirement: bool = False


def _relations(group):
    kinds = {t.kind for t in group}
    for topic in (t for t in group if t.kind in _TOPIC):
        # Membership has a topic object and a following requirement-set
        # complement. A leading "not me" is not a negated requirement.
        copulas = [t for t in group if t.kind == 'negation' and t.text in _NEGATIVE_COPULAS
            and topic.end <= t.start]
        memberships = [t for t in group if t.kind == 'membership' and topic.end <= t.start]
        negative_membership = any(
            any(t.kind in {'condition', 'require'} and verb.end <= t.start for t in group)
            and (verb.kind == 'negation' or any(t.kind == 'negation' and t.text not in _NEGATIVE_COPULAS
                and t.end <= verb.start for t in group))
            for verb in (*copulas, *memberships))
        if topic.kind == 'bathroom':
            if {'exclusive', 'self', 'use'} <= kinds:
                yield RoomRelation('exclusive_use_by_renter', BATH, topic)
        elif topic.kind == 'utilities':
            if negative_membership:
                yield RoomRelation('requirement_membership', UTILITIES, topic, True)
            elif 'inclusion' in kinds and 'rent_container' in kinds:
                yield RoomRelation('included_in_rent', UTILITIES, topic)
            elif kinds & {'separate', 'either', 'not_required', 'optional'}:
                yield RoomRelation('utility_requirement', UTILITIES, topic)
        else:
            membership = negative_membership and _TOPIC[topic.kind] != LANDLORD
            yield RoomRelation('requirement_membership' if membership else topic.kind,
                _TOPIC[topic.kind], topic, membership)


def _tokens(text):
    result = []
    pos = 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        matches = [(match.end(), kind, match) for kind, pattern in _TOKENS
                   if (match := pattern.match(text, pos)) is not None]
        if matches:
            end, kind, match = max(matches, key=lambda item: item[0])
            result.append(Token(kind, match.group(), pos, end))
        else:
            end = pos + 1
            result.append(Token('unknown', text[pos:end], pos, end))
        pos = end
    return result


def room_predicates(text):
    """Typed operator/complement composition only, with original local spans."""
    optional = optional_requirement_operands(text)
    if optional:
        return tuple(RoomPredicate(part.field, False, 'set', part.span,
            'optional_coordinated_requirement', (part.operator_span,))
            for part in optional if part.field in FIELDS)
    tokens = _tokens(text)
    groups, current = [], []
    for index, token in enumerate(tokens):
        # A repeated topic starts another signed proposition. A topic-less
        # contrast is instead a modality tail ("preferred but not mandatory").
        repeated_topic = token.kind == 'contrast' and any(
            following.kind in _TOPIC for following in tokens[index + 1:])
        coordinated_operands = (token.kind == 'join' and index > 0 and index + 1 < len(tokens)
            and tokens[index - 1].kind == tokens[index + 1].kind == 'utilities')
        if token.kind == 'join' and not coordinated_operands or repeated_topic:
            groups.append(current)
            current = []
        else:
            current.append(token)
    groups.append(current)
    # A single trailing approval may govern coordinated typed complements.
    # Distribute only across a completely covered complement list; unknown
    # subjects, negation and other operators never inherit this approval.
    trailing = [t for t in groups[-1] if t.kind == 'okay'] if groups else []
    complements = {'landlord', 'shared_bath', 'filler'}
    if (len(groups) > 1 and len(trailing) == 1
            and all(group and any(t.kind in {'landlord', 'shared_bath'} for t in group)
                    and all(t.kind in complements for t in group) for group in groups[:-1])
            and all(t.kind in complements | {'okay'} for t in groups[-1])):
        groups = [[*group, trailing[0]] for group in groups[:-1]] + [groups[-1]]
    result = []
    inherited_acceptance = None
    for group in groups:
        relations = tuple(_relations(group))
        if not relations:
            continue
        # Unknown words cannot hide inside an operator or typed complement.
        # Unknown independent siblings above do not erase supported siblings.
        if any(token.kind == 'unknown' for token in group):
            continue
        kinds = {token.kind for token in group}
        operation = 'remove' if 'clear' in kinds else 'set'
        negated_acceptance = any(left.kind == 'negation' and right.kind in {'accept', 'can'}
            for left, right in pairwise(group))
        negated_requirement = any(left.kind == 'negation' and left.text not in _NEGATIVE_COPULAS and right.kind == 'require'
            for left, right in pairwise(group))
        refusal = 'refuse' in kinds or negated_acceptance
        acceptance = bool(kinds & {'accept', 'can', 'okay'}) and not refusal
        for relation in relations:
            topic = relation.topic
            field = relation.field
            proof_start = group[0].start
            if operation == 'remove':
                value = None
            elif relation.negative_requirement:
                value = False
            elif negated_requirement:
                if field == LANDLORD:
                    continue
                value = False
            elif 'negation' in kinds and not negated_acceptance:
                continue
            elif topic.kind == 'landlord_options':
                if acceptance:
                    value = True
                else:
                    continue
            elif topic.kind == 'landlord':
                if refusal:
                    value = False
                elif acceptance and not kinds & {'not_required', 'optional'}:
                    value = True
                else:
                    continue
            elif topic.kind == 'shared_bath':
                if refusal:
                    value = True
                elif acceptance or inherited_acceptance is not None:
                    value = False
                    if not acceptance:
                        proof_start = inherited_acceptance
                else:
                    continue
            elif field == UTILITIES and ('separate' in kinds or 'either' in kinds and acceptance):
                if refusal:
                    continue
                value = False
            elif kinds & {'prefer', 'require'}:
                if refusal:
                    continue
                # A positive desire with a negated obligation stays desired;
                # the original modality span will constrain its strength.
                value = True
            elif kinds & {'not_required', 'optional'}:
                value = False
            else:
                continue
            guards = tuple((t.start, t.end) for t in group if t.kind == 'negation') if relation.negative_requirement else ()
            result.append(RoomPredicate(field, value, operation, (proof_start, group[-1].end),
                relation.name, guards))
        if acceptance and not kinds & {'refuse', 'not_required', 'optional'}:
            inherited_acceptance = group[0].start
    return tuple(result)


def cohabitation_object_spans(text):
    """Only the lexical object is hidden from speech-subject attribution.

    A source's speech verb/actor and every unknown sibling stay untouched.
    This is syntax, not an owned assertion or accepted room proof.
    """
    tokens = _tokens(text)
    spans = [(t.start, t.end) for t in tokens if t.kind == 'landlord'
        and any(t.kind in {'can', 'accept', 'refuse'} for t in tokens)]
    for clause in re.finditer(r'[^，,。；;!?！？\n]+', text):
        local = _tokens(clause.group())
        if (not any(t.kind == 'unknown' for t in local)
                and any(t.kind == 'okay' for t in local)
                and any(t.kind == 'landlord_options' for t in local)):
            spans.extend((clause.start() + t.start, clause.start() + t.end)
                for t in local if t.kind == 'landlord_options')
    return tuple(spans)


def clear_reference_is_current(text):
    """Past time modifies a named condition object of a current clear verb.

    No source, hypothetical, unknown text or signed set can use this exception.
    The actor checker still evaluates the entire original report separately.
    """
    tokens = _tokens(text)
    return (bool(tokens) and not any(t.kind == 'unknown' for t in tokens)
            and any(t.kind == 'clear' for t in tokens)
            and any(t.kind in _TOPIC for t in tokens))


def optional_operator_spans(text):
    lexical = tuple((t.start, t.end) for t in _tokens(text) if t.kind == 'optional')
    relational = tuple(span for part in room_predicates(text) for span in part.negated_obligation_spans)
    return (*lexical, *relational)


def room_requirement_evidence(source, *, actor_context=None):
    """One shared original-utterance/actual-renter proof for room operations."""
    from api.domain.rental_user_choices import (
        _declaration_text,
        owned_assertion_scope,
        unquoted_occurrence,
    )
    from api.domain.renter_actor import renter_assertion
    from api.domain.requirement_semantics import requirement_clauses

    proofs = []
    cursor = 0
    previous_actor = None
    consumed_to = 0
    clauses = requirement_clauses(source)
    for clause_index, clause in enumerate(clauses):
        start = source.index(clause, cursor)
        end = start + len(clause)
        cursor = end
        if start < consumed_to:
            continue
        # A typed complement may precede its owned approval/refusal across a
        # comma. Keep the entire literal relation for actor/polarity proof;
        # unknown predicates, another topic or reported speech cannot join it.
        head_tokens = _tokens(clause)
        if (clause_index + 1 < len(clauses)
                and any(t.kind in _TOPIC for t in head_tokens)
                and all(t.kind in {*_TOPIC, 'self', 'filler'} for t in head_tokens)):
            tail = clauses[clause_index + 1]
            tail_tokens = _tokens(tail)
            tail_start = source.index(tail, end)
            modal = {'accept', 'can', 'okay', 'refuse', 'not_required', 'optional'}
            if (tail_tokens and any(t.kind in modal for t in tail_tokens)
                    and all(t.kind in modal | {'self', 'filler', 'negation', 'contrast'} for t in tail_tokens)
                    and source[end:tail_start].strip() in {',', '，'}):
                end = tail_start + len(tail)
                clause = source[start:end]
                consumed_to = end
        if not unquoted_occurrence(source, start, end):
            previous_actor = None
            continue
        actor = renter_assertion(source, start, end, actor_context=actor_context)
        if actor is None:
            if (previous_actor is None
                    or not re.fullmatch(r'\s*[，,]\s*', source[previous_actor[1]:start])
                    or not owned_assertion_scope(source, start, end,
                        actual_target=previous_actor[2], adopted_actor_anchor=previous_actor[:2])):
                previous_actor = None
                continue
            actor_name = previous_actor[2]
            actor_low, actor_high = start, end
        else:
            actor_name = actor.actor
            actor_low, actor_high = actor.predicate_span
            previous_actor = (start, end, actor_name)
        declared = _declaration_text(clause)
        if declared != clause:
            predicate = declared
            offset = end - len(declared)
        else:
            offset = actor_low
            predicate = source[offset:actor_high]
            if actor_name not in {'self', '我', '我们', 'I', 'we'} and predicate.startswith(actor_name):
                offset += len(actor_name)
                predicate = source[offset:actor_high]
        modality_end = end
        if consumed_to != end and clause_index + 1 < len(clauses):
            tail = clauses[clause_index + 1]
            tail_tokens = _tokens(tail)
            # A topic-less modal tail qualifies this predicate, not a new
            # room topic. Keep its original comma and span in the proof.
            if (tail_tokens and any(t.kind == 'optional' for t in tail_tokens)
                    and all(t.kind in {'optional', 'contrast', 'filler'} for t in tail_tokens)):
                tail_start = source.index(tail, end)
                if source[end:tail_start].strip() in {',', '，'}:
                    modality_end = tail_start + len(tail)
        for part in room_predicates(predicate):
            predicate_end = offset + part.span[1]
            if predicate_end == end:
                predicate_end = modality_end
            proofs.append(RoomBooleanProof(part.field, part.value, part.operation,
                (offset + part.span[0], predicate_end),
                (offset + part.span[0], predicate_end),
                'self' if actor_name in {'self', '我', '我们', '本人', '我本人', '我自己', 'I', 'we'} else actor_name,
                (start, modality_end), part.relation))
    return tuple(proofs)
