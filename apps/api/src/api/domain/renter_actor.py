"""Pure actual-renter actor proof, retaining original contiguous source spans."""
import re
from dataclasses import dataclass
from enum import StrEnum

from api.domain.rental_language import CURRENT_SPEAKER_FOCUS


@dataclass(frozen=True)
class RenterAssertion:
    actor: str
    predicate_span: tuple[int, int]
    evidence_span: tuple[int, int]


_UNCERTAIN = re.compile(r"假设|如果|假如|比如|例如|是否|可能|也许|或许|大概|似乎|好像|貌似|听说|据说|不确定|曾经|以前|之前|住过|[?？“”「」『』\"]|\b(?:if|suppose|whether|maybe|perhaps|previously|used to|not sure)\b", re.IGNORECASE)
_SOURCE = re.compile(r"广告|房源|(?:房东|屋主|朋友|其他人|别人|(?<!其)他|她|有人)(?:说|写|表示|提到)|\b(?:advertisement|ad|listing|(?:landlord|owner|friend|he|she|someone)\s+(?:said|says))\b", re.IGNORECASE)
_POSTER_DENIAL = re.compile(r"(?:(?:不是|并非)(?:由)?(?:我|本人|我本人|我自己)(?:来)?(?:入住|住)|(?:我|本人|我本人|我自己)(?:并)?(?:不(?:来)?(?:入住|住)|不会(?:入住|住)(?=\s*(?:[，,。；;!?！？]|$))))")
_SUBJECT = re.compile(r"(?:(?:但|但是)\s*|but\s+)?" + CURRENT_SPEAKER_FOCUS + r"(?P<actor>我本人|我自己|我们|本人|我|实际入住者|实际入住人|入住者|入住人|他们|她们|他|她|\b(?:I|we|he|she|they)\b)\s*", re.IGNORECASE)
_PLURAL_SUBJECTS = frozenset({'他们', '她们', 'they'})
_HELPER = re.compile(r'(?:我本人|我自己|我们|本人|我)(?:现在|目前)?(?:在|是)?(?:帮|替|给)'
    r'(?P<actor>[^，,。；;！!？?\n]{1,20}?)(?:了解|寻找|找|租)'
    r'[^，,。；;！!？?\n]{0,60}(?:租房|房源|房间|房)')


def _paired_target(target):
    """Exact spouse relation, not a guessed alias or arbitrary coordinated list."""
    return bool(target and re.fullmatch(r'[^，,。；;：:和与及、/或谁哪]{1,12}'
        r'(?:和|与|及|、)(?:他|她)(?:的)?(?:先生|妻子|丈夫|太太|配偶)', target))


def _named_pair_target(target):
    """Two literal identities; never a couple proof without residence evidence."""
    from api.domain.rental_user_choices import _ambiguous_actor_target
    pair = re.fullmatch(r'(?P<left>[^，,。；;：:和与及、/或谁哪]{1,12})'
        r'(?:和|与|及|、)(?P<right>[^，,。；;：:和与及、/或谁哪]{1,12})', target or '')
    return bool(pair and pair['left'] != pair['right']
        and not any(_ambiguous_actor_target(pair[key]) for key in ('left', 'right')))


def _plural_target(target, *, reports=()):
    from api.domain.rental_language import household_counts
    if _paired_target(target) or bool(target and household_counts(target) == {2}):
        return True
    return bool(_named_pair_target(target) and any(
        helper is not None and (pair := _current_helper_pair(report, helper)) is not None
        and pair.actor == target for report in reports if (helper := _HELPER.search(report)) is not None))


def singular_reference_compatible(target):
    """Reject explicit plural/collective referents, never infer their count.

    This is a rejection floor for a singular pronoun, not an actor declaration
    or permission to inherit attributes. Ordinary ownership must still prove
    the named target and the complete original predicate.
    """
    from api.domain.rental_language import household_counts
    from api.domain.rental_user_choices import _ambiguous_actor_target
    return bool(target and not _ambiguous_actor_target(target)
        and not any(count > 1 for count in household_counts(target))
        and not re.search(r'们|一家|全家|全体|大家|众人|一群|团队|小组|父母|兄弟姐妹|'
            r'\b(?:they|them|family|parents|children|siblings|roommates|people|persons|group|team)\b',
            target, re.IGNORECASE))


def _current_helper_pair(report, helper):
    """Three conjunctive same-report proofs, rebuilt on every cold binding.

    Only the precise pair identity is adopted. This supplies no canonical
    people count, demographics, preferences, goal or execution permission.
    """
    from api.domain.rental_user_choices import (
        assertion_retracted_by_reference,
        owned_assertion_scope,
    )
    if (report[:helper.start()].strip() or len(tuple(helper.re.finditer(report))) != 1
            or not (_paired_target(helper['actor'].strip()) or _named_pair_target(helper['actor'].strip()))
            or not owned_assertion_scope(report, helper.start(), helper.end(), actual_target=helper['actor'].strip())):
        return None
    clauses = tuple(re.finditer(r'[^，,。；;！!？?\n]+', report))
    residence, exclusion = [], []
    for clause in clauses:
        text = clause.group().strip()
        if re.fullmatch(r'(?:他们|她们)(?:这对)?夫妻(?:两|2)(?:个)?人'
                r'(?:一起)?(?:搬|入住|搬进去|居住|住)(?:了)?', text):
            residence.append(clause)
        elif re.fullmatch(r'(?:我(?:(?:这个|这位|是)(?:男|女)?帮忙者)?|我本人|我自己|本人)'
                r'(?:并)?(?:不|不会|不来|不去)(?:入住|住|搬进去)', text):
            exclusion.append(clause)
        elif not (clause.start() <= helper.start() and helper.end() <= clause.end()) and re.search(r'入住|搬', text):
            return None  # A competing/current residence cannot be clipped away.
    if len(residence) != 1 or len(exclusion) != 1 or not helper.end() <= residence[0].start() < exclusion[0].start():
        return None
    # Qualifiers in the role's complete sentence still govern the proof,
    # including postposed citations. A later independent request to read ads
    # cannot turn an earlier actual household declaration into an ad quote.
    tails = [i for p in '。；;！!？?\n' if (i := report.find(p, exclusion[0].end())) >= 0]
    role_end = min(tails) if tails else len(report)
    role_scope = report[:role_end]
    if _SOURCE.search(role_scope) or _UNCERTAIN.search(role_scope):
        return None
    if assertion_retracted_by_reference(report, exclusion[0].end()):
        return None
    # A subsequent backward-looking qualifier may retract the complete role
    # proof across a sentence boundary. Unlike an independent ad-read request,
    # it explicitly refers to the preceding situation/description as a whole.
    for later in re.finditer(r'[^。；;！!？?\n]+', report[role_end:]):
        text = later.group().strip()
        backward = re.match(r'(?:以上|上述|上面|前面)(?:的)?'
            r'(?:情况|内容|描述|安排|说法|话)?(?:都|只|仅)?(?:是|不是|并非|不代表)', text)
        if backward and (_SOURCE.search(text) or _UNCERTAIN.search(text)
                or re.search(r'不是.{0,12}(?:实际|当前)|不代表.{0,12}(?:实际|当前)', text)):
            return None
    return RenterDeclaration(helper['actor'].strip(), (helper.start(), exclusion[0].end()), DeclarationStatus.AFFIRMED)


def _uncertain_current_assertion(text):
    matches = tuple(_UNCERTAIN.finditer(text))
    if not matches:
        return False
    from api.domain.room_requirement_proof import clear_reference_is_current
    return not (all(m.group() in {'以前', '之前'} for m in matches)
                and clear_reference_is_current(text))


def _actual_poster_nonresidence(report):
    """Explicit current denial blocks default-self; it names no replacement."""
    from api.domain.rental_user_choices import unquoted_occurrence
    for clause in re.finditer(r'[^。；;！!\n]+', report):
        if (_POSTER_DENIAL.search(clause.group())
                and not _SOURCE.search(clause.group())
                and not _UNCERTAIN.search(clause.group())
                and unquoted_occurrence(report, clause.start(), clause.end())):
            return True
    return False


class DeclarationStatus(StrEnum):
    AFFIRMED = "affirmed"
    AMBIGUOUS = "ambiguous"
    NONACTUAL = "nonactual"


@dataclass(frozen=True)
class RenterDeclaration:
    actor: str
    span: tuple[int, int]
    status: DeclarationStatus


_NONACTUAL = re.compile(r"假设|如果|假如|比如|例如|曾经|以前|之前|住过|[“”「」『』\"]|\b(?:if|suppose|previously|used to|example)\b", re.IGNORECASE)
_ACTOR_PREDICATE = re.compile(r"入住|(?:是|为).{0,12}(?:租客|租住人)|住(?:$|这|那|还|不|没|过)")
# Closed business-topic nouns, not actor names or complete user phrases. They
# also permit ordinary topic omission of the grammatical subject after a role.
_OTHER_NEED = re.compile(r"(?:(?:我的|我们的|他的|她的))?(?:是否)?(?:做饭|煮饭|小煮|访客|宠物|预算|月租|租金|通勤|租期|家具|独卫|水电|学校|入住(?:时间|日期))")


def renter_declarations(report):
    """Typed role certainty is independent of a different predicate's certainty.

    Explicit-subject, non-actor predicates may be uncertain without making an
    affirmed role declaration uncertain. Source/quote/conditional qualifiers are
    never masked, including when postposed after the declaration.
    """
    from api.domain.rental_user_choices import (
        _actor_target,
        _ambiguous_actor_target,
        owned_assertion_scope,
    )
    clauses = tuple(re.finditer(r"[^，,。；;！!\n]+", report))
    declarations = []
    # A denied old residence coordinated with an affirmed replacement has
    # one new subject. Source/hypothesis/uncertainty fences still own the scope.
    residence = r'(?:入住|搬进去|搬家|搬|住)'
    replacement = re.compile(r'(?:(?:现在|目前|今天)\s*)?不是'
        r'(?P<old>[^，,。；;！!？?\n]{1,20}?)' + residence + r'(?:了)?\s*[，,]?\s*'
        r'(?:(?:现在|目前|今天)\s*)?(?:而)?是'
        r'(?P<new>[^，,。；;！!？?\n]{1,20}?)' + residence + r'(?:了)?')
    for change in replacement.finditer(report):
        left = max((report.rfind(p, 0, change.start()) for p in '。；;！!\n'), default=-1) + 1
        tails = [i for p in '。；;！!\n' if (i := report.find(p, change.end())) >= 0]
        scope = report[left:min(tails) if tails else len(report)]
        if _SOURCE.search(scope) or _NONACTUAL.search(scope):
            status = DeclarationStatus.NONACTUAL
        elif _UNCERTAIN.search(scope) or _ambiguous_actor_target(change['new']):
            status = DeclarationStatus.AMBIGUOUS
        else:
            status = DeclarationStatus.AFFIRMED
        declarations.append(RenterDeclaration(change['new'].strip(), change.span(), status))
    for clause in clauses:
        candidate = _actor_target(clause.group().strip())
        if candidate is None:
            continue
        left = max((report.rfind(p, 0, clause.start()) for p in "。；;！!\n"), default=-1) + 1
        tails = [i for p in "。；;！!\n" if (i := report.find(p, clause.end())) >= 0]
        right = min(tails) if tails else len(report)
        contextual = list(report)
        for other in clauses:
            if not (clause.end() <= other.start() < right):
                continue
            part = other.group().strip()
            subject = _SUBJECT.match(part)
            predicate = part[subject.end():] if subject else part
            other_need = _OTHER_NEED.match(predicate)
            if ((other_need or subject and not _ACTOR_PREDICATE.search(predicate))
                    and not _SOURCE.search(part) and not _NONACTUAL.search(part)):
                contextual[other.start():other.end()] = ' ' * (other.end()-other.start())
        contextual = ''.join(contextual)
        scope = contextual[left:right]
        # In an explicit current residence declaration, a past modifier in an
        # earlier independent clause qualifies that earlier role, not the new
        # current subject. Source/hypothesis/quote markers are never exempt.
        current_role = bool(re.match(r'\s*(?:现在|目前)', clause.group()))
        assertion_start = clause.start()
        def applies_to_current(match, current_role=current_role, left=left, assertion_start=assertion_start):
            return not (current_role and match.group() in {'以前', '之前'}
                and left + match.end() <= assertion_start)
        nonactual = any(applies_to_current(m) for m in _NONACTUAL.finditer(scope))
        uncertain = any(applies_to_current(m) for m in _UNCERTAIN.finditer(scope))
        if _SOURCE.search(scope) or nonactual:
            status = DeclarationStatus.NONACTUAL
        elif (_ambiguous_actor_target(candidate) or uncertain
                or not owned_assertion_scope(contextual, clause.start(), clause.end(), actual_target=candidate)):
            status = DeclarationStatus.AMBIGUOUS
        else:
            status = DeclarationStatus.AFFIRMED
        start = clause.start() + len(clause.group()) - len(clause.group().lstrip())
        declarations.append(RenterDeclaration(candidate, (start, clause.end()), status))
    return tuple(declarations)


def _legacy_renter_assertion(report, start, end):
    """Authorize a predicate's subject, never infer an actor from a name/gender.

    Third-person/omitted subjects inherit only one explicit current actual renter
    in the same complete report. A competing actor or tainted declaration cannot
    be discarded by clipping to the final clause. Returned spans are original.
    """
    from api.domain.rental_user_choices import (
        _SELF_ACTORS,
        _adjacent_occupant_attributions,
        owned_assertion_scope,
    )
    text = report[start:end]
    subject = _SUBJECT.match(text)
    actor = subject['actor'] if subject else None
    explicit_role = actor in {'实际入住者', '实际入住人', '入住者', '入住人'}
    self_actor = actor in _SELF_ACTORS or (actor or '').lower() in {'i', 'we'}
    third_actor = (actor or '').lower() in {'他', '她', 'he', 'she', *_PLURAL_SUBJECTS}
    anchor = None
    target = None
    # Determine the current actor epoch from the COMPLETE utterance before
    # admitting any selected clause. A later actual replacement cannot be
    # hidden by clipping evidence to an earlier actor's need.
    declarations = renter_declarations(report)
    current_actor, epoch_start = 'self', 0
    for declaration in declarations:
        if declaration.status == DeclarationStatus.NONACTUAL:
            continue
        normalized = ('self' if declaration.actor in _SELF_ACTORS else declaration.actor
                      ) if declaration.status == DeclarationStatus.AFFIRMED else None
        if normalized != current_actor:
            current_actor, epoch_start = normalized, declaration.span[0]
    if current_actor is None or start < epoch_start:
        return None
    if current_actor == 'self' and not declarations and _actual_poster_nonresidence(report):
        return None
    clauses = tuple(re.finditer(r"[^，,。；;！!\n]+", report[:start]))
    for declaration in declarations:
        if declaration.status == DeclarationStatus.AFFIRMED and declaration.span[1] <= start:
            anchor, target = declaration, declaration.actor
    if actor is None and target is not None and text.startswith(target):
        actor = target
        subject_end = len(target)
    else:
        subject_end = subject.end() if subject else 0
    nonself = target is not None and target not in _SELF_ACTORS
    if self_actor and nonself:
        return None
    if third_actor and not nonself:
        return None
    if (actor or '').lower() in _PLURAL_SUBJECTS and not _plural_target(target):
        return None
    if third_actor and (actor or '').lower() not in _PLURAL_SUBJECTS:
        # Gender, when explicit, belongs to the literal actor apposition. Never
        # derive it from a relationship/name to authorize a pronoun.
        stated = {f.value for f in _adjacent_occupant_attributions(report, 0, target_only=True)
                  if f.span[0] == anchor.span[0]}
        pronoun_gender = 'male' if actor.lower() in {'他', 'he'} else 'female'
        if stated and stated != {pronoun_gender}:
            return None
    if explicit_role:
        target = actor
        anchor = None  # The current explicit renter role is self-contained.
    elif actor is None and nonself:
        pass  # Subject omission inherits the actual renter, not the poster.
    elif not (self_actor or third_actor or actor is None or actor == target):
        return None
    adopted_anchor = (anchor.span if anchor is not None
        and (third_actor or actor == target) else None)
    if not owned_assertion_scope(report, start, end, actual_target=target, adopted_actor_anchor=adopted_anchor):
        return None
    if _uncertain_current_assertion(text):
        return None
    # A comma selector cannot strip a modal-only lead-in from its assertion.
    if re.search(r"(?:可能|也许|或许|大概|似乎|好像|貌似|听说|据说|不确定|\b(?:maybe|perhaps|not sure)\b)\s*[，,]\s*$", report[:start], re.IGNORECASE):
        return None
    evidence_start = start
    if nonself and not self_actor and not explicit_role:
        # Whole declaration scope, including source/conditional lead-ins across
        # sentences, must remain authoritative. A bare pronoun is never enough.
        if _SOURCE.search(report[:start]) or _UNCERTAIN.search(report[:anchor.span[0]]):
            return None
        for clause in clauses:
            if clause.start() < anchor.span[1]:
                continue
            part = clause.group().strip()
            if _POSTER_DENIAL.fullmatch(part):
                continue
            if _UNCERTAIN.search(part) or _SOURCE.search(part):
                return None
            # A second personal subject makes an unqualified pronoun ambiguous.
            # Count/gender apposition has no predicate and remains the same actor.
            if re.search(r"(?:朋友|室友|同事|别人|其他人|另一|他|她)|[^，,。；;]{1,20}(?:也|会|需要|想要|来探望|来说|说)", part):
                return None
            person = re.fullmatch(r"(?P<subject>[^，,。；;]{1,20}?)(?:是|为)(?:一(?:个|名|位))?(?:男生|女生|男性|女性|学生|上班族)", part)
            if person and person['subject'] != target:
                return None
        evidence_start = anchor.span[0]
    predicate_start = start + subject_end
    return RenterAssertion(actor=target or actor or 'self', predicate_span=(predicate_start, end),
                           evidence_span=(evidence_start, end))


@dataclass(frozen=True)
class RenterActorContext:
    """Ephemeral SERVER data; never accepted from a model/public DTO.

    Report ownership comes from the caller's loaded task, not this record.
    No historical value is promoted into a current predicate or permission.
    """
    owner_id: str
    task_id: str
    epoch: int
    message_id: str
    current_message_sha256: str
    reports: tuple[str, ...]
    actor_label: str | None
    inheritance_blocked: bool
    report_index: int | None
    report_sha256: str | None
    quote: str | None
    span: tuple[int, int] | None


def _report_sha(text):
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()


def _owned_actor_binding(owned_context):
    keys = ('owner_id', 'task_id', 'epoch', 'message_id')
    if not isinstance(owned_context, dict) or not all(key in owned_context for key in keys):
        raise ValueError('RENTER_CONTEXT_OWNED_BINDING_REQUIRED')
    identity = {key: owned_context[key] for key in keys}
    if (any(not isinstance(identity[key], str) or not identity[key] for key in ('owner_id', 'task_id', 'message_id'))
            or type(identity['epoch']) is not int or identity['epoch'] < 0):
        raise ValueError('RENTER_CONTEXT_OWNED_BINDING_REQUIRED')
    return identity


def bind_renter_actor_context(*, reports, current_message, owned_context):
    """Bind only caller-loaded same-task/epoch user reports, never model notes.

    Helping a named renter with rentals plus explicit poster non-residence is
    an actual role declaration. A relation name supplies NO gender or age.
    Ambiguous actual replacements invalidate old inheritance; source or
    hypothetical declarations cannot establish a new actor.
    """
    identity = _owned_actor_binding(owned_context)
    if (not isinstance(reports, tuple) or not reports or not all(isinstance(text, str) for text in reports)
            or reports[-1] != current_message):
        raise ValueError('RENTER_CONTEXT_REPORTS_CURRENT_MISMATCH')
    from api.domain.rental_user_choices import (
        _SELF_ACTORS,
        _ambiguous_actor_target,
        owned_assertion_scope,
    )
    active = None
    for index, report in enumerate(reports):
        declarations = list(renter_declarations(report))
        # Exact bounded role grammar, not a list of relative/person aliases.
        helper = _HELPER.search(report)
        denial = re.search(r'(?:我本人|我自己|本人|我)(?:并)?(?:不|不会|不来|不去)(?:入住|住|搬进去)', report)
        group = _current_helper_pair(report, helper) if helper is not None else None
        if group is not None:
            declarations.append(group)
        if helper is not None and denial is not None and not _SOURCE.search(report) and not _UNCERTAIN.search(report):
            low, high = min(helper.start(), denial.start()), max(helper.end(), denial.end())
            if owned_assertion_scope(report, helper.start(), helper.end()):
                actor = helper['actor'].strip()
                if group is None:
                    declarations.append(RenterDeclaration(actor, (low, high),
                        DeclarationStatus.AMBIGUOUS if _ambiguous_actor_target(actor) else DeclarationStatus.AFFIRMED))
        for declaration in sorted(declarations, key=lambda item: item.span[0]):
            if declaration.status == DeclarationStatus.NONACTUAL:
                continue
            actor = 'self' if declaration.actor in _SELF_ACTORS else declaration.actor
            active = (actor if declaration.status == DeclarationStatus.AFFIRMED else None,
                declaration.status == DeclarationStatus.AMBIGUOUS, index, declaration.span)
    if active is None:
        actor, blocked, index, span = None, any(_actual_poster_nonresidence(r) for r in reports), None, None
    else:
        actor, blocked, index, span = active
    return RenterActorContext(**identity, current_message_sha256=_report_sha(current_message), reports=reports,
        actor_label=actor, inheritance_blocked=blocked, report_index=index,
        report_sha256=_report_sha(reports[index]) if index is not None else None,
        quote=reports[index][slice(*span)] if index is not None else None, span=span)


def validate_renter_actor_context(context, *, owned_context, message):
    """Not an authorization service: caller supplies actual loaded task binding."""
    if not isinstance(context, RenterActorContext):
        raise ValueError('RENTER_CONTEXT_SERVER_TYPE_REQUIRED')  # noqa: TRY004 - domain rejection boundary
    identity = _owned_actor_binding(owned_context)
    if (any(getattr(context, key) != value for key, value in identity.items())
            or context.current_message_sha256 != _report_sha(message)):
        raise ValueError('RENTER_CONTEXT_BINDING_MISMATCH')
    rebuilt = bind_renter_actor_context(reports=context.reports, current_message=message, owned_context=identity)
    if context != rebuilt:
        raise ValueError('RENTER_CONTEXT_PROOF_MISMATCH')


def renter_assertion(report, start, end, *, actor_context=None):
    """Shared current predicate proof; optional inherited actor never supplies values."""
    if actor_context is None:
        return _legacy_renter_assertion(report, start, end)
    if not isinstance(actor_context, RenterActorContext) or actor_context.current_message_sha256 != _report_sha(report):
        raise ValueError('RENTER_CONTEXT_CURRENT_MESSAGE_MISMATCH')
    if actor_context.inheritance_blocked:
        return None
    if actor_context.actor_label in (None, 'self'):
        return _legacy_renter_assertion(report, start, end)
    from api.domain.rental_user_choices import _SELF_ACTORS, owned_assertion_scope
    text = report[start:end]
    subject = _SUBJECT.match(text)
    if subject and subject['actor'] in _SELF_ACTORS:
        return None  # A poster cannot replace the actual renter by changing pronoun.
    if (subject and subject['actor'].lower() in {'他', '她', 'he', 'she'}
            and not singular_reference_compatible(actor_context.actor_label)):
        return None
    if (subject and subject['actor'].lower() in _PLURAL_SUBJECTS
            and not _plural_target(actor_context.actor_label, reports=actor_context.reports)):
        return None
    if _SOURCE.search(text) or _uncertain_current_assertion(text):
        return None
    anchor = None
    for clause in re.finditer(r'[^，,。；;！!\n]+', report[:start]):
        previous = clause.group().strip()
        reference = _SUBJECT.match(previous)
        if (reference and reference['actor'].lower() in {'他', '她', 'he', 'she', *_PLURAL_SUBJECTS}
                and not _SOURCE.search(previous) and not _UNCERTAIN.search(previous)
                and owned_assertion_scope(report, clause.start(), clause.end(), actual_target=actor_context.actor_label)):
            anchor = (clause.start(), clause.end())
    if not owned_assertion_scope(report, start, end, actual_target=actor_context.actor_label, adopted_actor_anchor=anchor):
        return None
    if re.search(r'(?:可能|也许|或许|不确定|听说|据说)\s*[，,]\s*$', report[:start]):
        return None
    return RenterAssertion(actor_context.actor_label,
        (start + (subject.end() if subject else 0), end), (start, end))
