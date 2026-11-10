"""Effective minimum capability of an accepted cooking report, not ad policy."""
import re
from dataclasses import dataclass
from enum import StrEnum


class CookingMinimum(StrEnum):
    LIGHT = "light"
    NORMAL = "normal"


def affirmative_cooking_minimum(clause):
    """Affirmative need/capability/sufficiency, not a cooking keyword alone.

    Attribution belongs to the full owned report and is checked by callers.
    Temporal and personal prefixes compose with the same need modality.
    """
    if re.search(r"假设|如果|例如|比如|是否|要不要|[?？]|(?:小煮|简单煮|做饭|晚饭).{0,6}[吗么嘛]\s*$|\b(?:if|suppose|whether)\b", clause, re.IGNORECASE):
        return None
    if re.search(r"取消|不再要求|不要求|不需要|不用|不必|不能|不可|不接受|no longer|not required|\b(?:no|don't|do not)\b", clause, re.IGNORECASE):
        return None
    prefix = r"(?:(?:但|但是)?(?:我(?:们)?|本人)?(?:现在|目前|平时|每天|入住时)?(?:做饭)?(?:现在|目前)?(?:还是|仍然|仍)?)"
    modality = r"(?:只(?:要|需|需要)?|需要|要|必须|能|可(?:以)?|允许|接受)(?:能|可(?:以)?)?"
    normal = r"(?:正常(?:做)?(?:晚饭|做饭|煮饭)|炒菜)"
    if (re.fullmatch(prefix + r"(?:" + modality + r")?" + normal, clause.strip(), re.IGNORECASE)
            or re.fullmatch(prefix + modality + r"(?:做饭|煮饭|做晚饭)", clause.strip(), re.IGNORECASE)
            or re.fullmatch(r"不是只煮面|非仅小煮|not just light cooking|(?:(?:I|we) )?(?:needs?|requires?) (?:normal cooking|to cook)", clause.strip(), re.IGNORECASE)):
        return CookingMinimum.NORMAL
    light = r"(?:小煮|简单(?:小)?煮)"
    sufficient = r"(?:即可|就行|就够|够用|足够|就可以|可以)(?:了)?"
    bonus = r"(?:更好|最好|会加分|是加分项)"
    obligation = r"(?:得|必须|需要)(?:能|可以)?允许"
    if re.fullmatch(prefix + r"(?:" + modality + light + r"(?:" + sufficient + r"|" + bonus + r")?|" + light + r"(?:" + sufficient + r"|" + obligation + r"|" + bonus + r"))", clause.strip(), re.IGNORECASE):
        return CookingMinimum.LIGHT
    if re.fullmatch(r"(?:(?:(?:I|we) )?(?:needs?|requires?|wants?) )?(?:light cooking)(?: (?:is enough|suffices))?", clause.strip(), re.IGNORECASE):
        return CookingMinimum.LIGHT
    return None


@dataclass(frozen=True)
class CookingRequirementEvidence:
    required: bool
    minimum: CookingMinimum | None
    span: tuple[int, int]
    actor: str
    preference: bool = False


def negative_cooking_pattern():
    """Shared signed predicate grammar, with no actor or source authority."""
    temporal = r"(?:(?:现在|目前|平时|每天|入住时)\s*)*"
    cooking = r"(?:做饭|煮饭|开火|开伙|小煮|简单煮)"
    negative_need = r"(?:不(?:会)?|(?:不需要|不要求|不用|不必)(?:能|可以)?)"
    return (r"(?:也)?(?:" + temporal + r"(?:(?:也)?(?:可以|能)(?:接受)?|接受)?" + negative_need + cooking + r"(?:也(?:可以|行))?"
                + r"|" + temporal + cooking + r"(?:不强求|不是必须|可有可无|无所谓|不作要求|不做要求)"
                + r"|(?:取消|不再保留)(?:之前)?(?:的)?" + cooking + r"(?:要求|需求)"
                + r"|(?:do not|don't|will not|won't) (?:need to cook|cook)|(?:do not|don't) (?:need|require) cooking"
                + r"|cooking (?:is )?(?:optional|not required)|no longer (?:need to cook|require cooking))")


def cooking_preference_predicate(predicate):
    """Positive importance/bonus syntax; never proof of actor or capability."""
    return bool(re.fullmatch(
        r"(?:(?:现在|目前|平时|入住时)\s*)*(?:做饭|煮饭|开火|cooking)"
        r"(?:比较重要|很重要|更重要|是加分项|只是加分项|会加分|有更好| is important| is a bonus)",
        predicate.strip(), re.IGNORECASE))


def cooking_requirement_predicate(predicate):
    """Signed cooking choice syntax; actor authority is a separate proof."""
    text = predicate.strip()
    # Coordination changes neither the signed predicate nor its original
    # evidence span. Callers still prove the WHOLE report's actor/source first;
    # one connective cannot hide an unknown, conditional or changed subject.
    connective = re.match(r"(?:而且|并且|以及|同时|也)\s*|(?:and|also)\s+", text, re.IGNORECASE)
    if connective is not None:
        text = text[connective.end():].strip()
    from api.domain.room_requirement_proof import optional_requirement_operands
    if any(part.field == 'cooking.required' for part in optional_requirement_operands(text)):
        return False, None
    if cooking_preference_predicate(text):
        return True, None
    minimum = affirmative_cooking_minimum(text)
    if minimum is not None:
        return True, minimum
    # A dining habit may share its already-proven renter subject with an
    # explicit negated cooking need. The habit alone proves no requirement.
    if re.fullmatch(r'(?:(?:eat|dine) out\s+and\s+)?' + negative_cooking_pattern(), text, re.IGNORECASE):
        return False, None
    temporal = r"(?:(?:现在|目前|平时|每天|入住时)\s*)*"
    if re.fullmatch(temporal + r"(?:需要|要|必须|能|可以|允许)?(?:做饭|煮饭|开火)|(?:needs?|requires?) cooking", text, re.IGNORECASE):
        return True, None
    return None


def cooking_requirement_evidence(quote, *, report=None, report_start=0, actor_context=None):
    """Selected evidence cannot discard the same renter's opposing assertion.

    The original report owns actor/currentness/source proof. Clause selection
    narrows the evidence span, not the authority used to resolve its meaning.
    No last-clause or undecided-keyword heuristic settles a current conflict.
    """
    report = quote if report is None else report
    complete = _cooking_requirement_proofs(report, report=report, actor_context=actor_context)
    selected = complete if quote == report and report_start == 0 else _cooking_requirement_proofs(
        quote, report=report, report_start=report_start, actor_context=actor_context)
    return tuple(proof for proof in selected if not any(
        other.actor == proof.actor and other.required != proof.required for other in complete))


def _cooking_requirement_proofs(quote, *, report, report_start=0, actor_context=None):
    """Signed original-span predicates, before same-actor conflict admission."""
    from api.domain.rental_user_choices import _SELF_ACTORS
    from api.domain.renter_actor import renter_assertion
    cursor = report_start
    proofs = []
    from api.domain.requirement_semantics import requirement_clauses
    for clause in requirement_clauses(quote or ""):
        start = report.find(clause, cursor)
        if start < 0:
            continue
        cursor = start + len(clause)
        # Constructive cooking contrast is not a denial of renter identity.
        scope_report = re.sub(r"不是只煮面", lambda m: ' ' * len(m.group()), report)
        actor = renter_assertion(report if actor_context is not None else scope_report,
            start, cursor, actor_context=actor_context)
        if (actor is None and actor_context is not None and actor_context.actor_label in (None, 'self')
                and not actor_context.inheritance_blocked and scope_report != report):
            # Existing constructive cooking contrast keeps its lexical scope
            # mask, while the original current context/hash was checked above.
            from api.domain.renter_actor import _legacy_renter_assertion
            actor = _legacy_renter_assertion(scope_report, start, cursor)
        if actor is None:
            continue
        actor_identity = ('self' if actor.actor in _SELF_ACTORS
            or actor.actor.lower() in {'self', 'i', 'we'} else actor.actor)
        predicate = report[slice(*actor.predicate_span)]
        choice = cooking_requirement_predicate(predicate)
        if choice is not None:
            required, minimum = choice
            proofs.append(CookingRequirementEvidence(required, minimum, actor.evidence_span, actor_identity,
                cooking_preference_predicate(predicate)))
        else:
            from api.domain.rental_user_choices import composed_assertion_parts
            # The complete original compound already passed renter_assertion.
            # A recognized child cannot shed a denied/quoted/source qualifier.
            for low, high, topic, value in composed_assertion_parts(predicate):
                if topic == 'cooking':
                    required = value != 'none'
                    minimum = CookingMinimum(value) if value in {'light', 'normal'} else None
                    proofs.append(CookingRequirementEvidence(required, minimum,
                        (actor.evidence_span[0], actor.predicate_span[0] + high), actor_identity))
    return tuple(proofs)


def cooking_need_evidence(quote, *, report=None, report_start=0):
    return tuple(p for p in cooking_requirement_evidence(quote, report=report, report_start=report_start)
                 if p.required and p.minimum is not None)


def quoted_cooking_minimum(quote, *, report=None, report_start=0):
    """Only unambiguous actual-renter affirmative clauses grant a need."""
    levels = {p.minimum for p in cooking_need_evidence(quote, report=report, report_start=report_start)}
    return next(iter(levels)) if len(levels) == 1 else None


def effective_cooking_minimum(state):
    values = {v.field.value: v for v in state.values}
    canonical = values.get("cooking.required")
    if canonical is not None:
        return quoted_cooking_minimum(canonical.evidence_text) if canonical.value is True else None
    legacy = values.get("policy.cooking")
    return quoted_cooking_minimum(legacy.evidence_text) if legacy else None


def cooking_evidence_changes(op, previous):
    return (op.field.value in {"cooking.required", "policy.cooking"}
        and quoted_cooking_minimum(op.evidence_text) is not None
        and quoted_cooking_minimum(op.evidence_text) != quoted_cooking_minimum(previous.evidence_text))


def validate_cooking_transition(original, current, message):
    requested = quoted_cooking_minimum(message)
    previous = effective_cooking_minimum(original)
    if (requested is not None and previous is not None and requested != previous
            and effective_cooking_minimum(current) != requested):
        raise ValueError("COOKING_MINIMUM_CHANGE_NOT_SAVED: submit the current cooking_minimum and its literal quote before claiming or executing the downgrade")
