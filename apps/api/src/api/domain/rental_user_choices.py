"""Literal owned-user choices, never inferred property facts or clipped notes."""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, ConfigDict

_projection_scope = ContextVar("owned_report_projection_scope", default=None)


@contextmanager
def user_choice_projection_scope():
    """Reuse immutable literal projections only within one synchronous read.

    This never caches accepted preferences, actor contexts or property decisions.
    Exact complete reports remain the key; owner/task/source validation and each
    candidate's current assessment still run. Nothing survives the outer scope.
    """
    if _projection_scope.get() is not None:
        yield
        return
    token = _projection_scope.set({})
    try:
        yield
    finally:
        _projection_scope.reset(token)


def memoized_report_literal(producer, reports, *, accepted=()):
    """Reuse a pure immutable literal value in the existing synchronous scope.

    Both ordered report partitions are exact keys. This stores no actor proof,
    accepted state, assessment, permission or provider work, and never outlives
    the outer report scope. Unstable/large inputs and exceptions are not cached.
    """
    cache = _projection_scope.get()
    stable = (isinstance(reports, (tuple, list)) and isinstance(accepted, (tuple, list))
        and all(isinstance(r, str) for r in (*reports, *accepted))
        and sum(map(len, (*reports, *accepted))) <= 32768)
    key = ('literal', producer, tuple(reports), tuple(accepted)) if stable else None
    if cache is not None and key is not None and key in cache:
        return cache[key]
    result = producer(reports, accepted=accepted)
    if (cache is not None and key is not None and len(cache) < 128
            and (result is None or isinstance(result, str))):
        cache[key] = result
    return result


class UserChoiceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    topic: Literal["visitors", "cooking", "landlord_resident", "pets", "occupant_gender", "smoking"]
    value: str
    quote: str
    span: tuple[int, int]
    report_index: int
    authority: Literal["owned_user_report_not_property_fact"] = "owned_user_report_not_property_fact"


# Anchored direct personal clauses, not substring classifiers. There is no
# ability here to turn a property rule such as 不允许访客 into user acceptance.
_PATTERNS = {
    "smoking": {
        "no_smoking": r"(?:我(?:们)?|实际入住者|入住者|也)?不(?:会)?(?:吸烟|抽烟)|(?:I|we) (?:do not|don't) smoke|(?:a )?non-smoker",
        "smokes": r"(?:我(?:们)?|实际入住者|入住者)(?:会|有时|偶尔)?(?:吸烟|抽烟)|(?:I|we) smoke",
    },
    "visitors": {
        "not_required": r"(?:我(?:们)?(?:平时|入住时)?(?:会)?|也)?(?:无访客|不(?:会)?(?:带(?:访客|朋友(?:回家|来(?:访)?)?|人)|(?:接待|招待)(?:访客|朋友))|不(?:需要|要求)(?:访客|朋友来访))|(?:I|we) (?:do not|don't|will not|won't) (?:have|bring|need) (?:visitors|guests)",
        "flexible": r"(?:访客|带(?:访客|朋友|人))(?:(?:的)?(?:条件|要求))?(?:都可以|不限|无所谓|不作要求|不做要求|没有要求|不要求)|(?:访客)(?:方面)?(?:灵活|随便)",
        "required": r"(?:我(?:们)?(?:入住时)?(?:会|要|需要)|(?:必须|需要))(?:允许)?(?:带)?(?:访客|朋友(?:来访|回家)?)|(?:允许|能带)(?:访客|朋友)(?:是必须的|更好|加分)|(?:I|we) (?:need|require|will have) (?:visitors|guests)",
    },
    "landlord_resident": {
        "accept_restriction": r"(?:我(?:们)?(?:也)?(?:可以)?|也可以|可以)?(?:接受|不介意)(?:与|和|跟)?(?:屋主|房东)(?:同住|一起住)|(?:我(?:们)?(?:也)?|也)?(?:能|可以)(?:与|和|跟)(?:屋主|房东)(?:同住|一起住|住)|(?:I|we) (?:am|are) (?:okay|fine) with (?:living|staying) with (?:the )?(?:landlord|owner)",
        "refuse_restriction": r"(?:我(?:们)?(?:也)?|也)?(?:不能接受|不接受|不想|不要)(?:与|和|跟)?(?:屋主|房东)(?:同住|一起住)|(?:我(?:们)?(?:也)?|也)?不能(?:与|和|跟)(?:屋主|房东)(?:同住|一起住)|(?:I|we) (?:do not|don't) (?:accept|want) (?:living|staying) with (?:the )?(?:landlord|owner)",
    },
    "pets": {
        "has_pets": r"我(?:们)?(?:有|养|会带|带)(?:[一二两三四五六七八九十0-9]+)?(?:只|条)?(?:猫|狗|宠物)",
        "no_pets": r"(?:我(?:们)?(?:入住时)?|也)?(?:无|没有|没养|没|不养|不带|不会带)(?:任何)?宠物|(?:I|we) (?:(?:do not|don't) (?:have|bring) (?:any )?pets|have no pets)|without pets",
    },
}


def composed_assertion_parts(text):
    """Closed, fully covered predicate sequence with exact local occurrences.

    This is syntax only. Callers must first prove the COMPLETE report's actor,
    modality and provenance. Explicit coordinated siblings may be independently
    supported; unknown siblings never supply a fact or erase parent scope.
    """
    from api.domain.cooking_need import negative_cooking_pattern
    patterns = [(topic, value, re.compile('(?:' + pattern + ')', re.IGNORECASE))
        for topic, values in _PATTERNS.items() for value, pattern in values.items()]
    patterns.append(('cooking', 'none', re.compile(
        r'(?:(?:我(?:们)?|本人|实际入住者|入住者)\s*)?(?:' + negative_cooking_pattern() + ')', re.IGNORECASE)))
    if not text or len(text) > 500:
        return ()
    declared = _declaration_text(text)
    # A contrast joins complete predicates; it does not change their actor.
    # Whole-report provenance runs before this syntax layer, so quoted or
    # hypothetical contrasts cannot acquire current-speaker authority here.
    declared = re.sub(r'^(?:但是|但)\s*(?=我)', '', declared)
    offset = len(text) - len(declared)
    if offset:
        return tuple((start + offset, end + offset, topic, value)
            for start, end, topic, value in composed_assertion_parts(declared))
    # A universal modifier belongs between an explicit plural self subject and
    # its complete predicate. This is syntax, not actor authority: the caller
    # must still prove the original whole report. In particular 不都/并非都
    # cannot be erased into a positive or universally negative assertion.
    universal = re.match(r'(我们)(?:(?:现在|目前|平时|入住时)\s*)*(?:也)?都', text)
    if universal is not None:
        subject_end = universal.end(1)
        removed = universal.end() - subject_end
        normalized = text[:subject_end] + text[universal.end():]
        return tuple((start if start < subject_end else start + removed,
                      end if end <= subject_end else end + removed, topic, value)
            for start, end, topic, value in composed_assertion_parts(normalized))
    # An enumeration separates complete predicates, not an arbitrary suffix.
    # Authority still belongs to the original WHOLE clause in every caller.
    # Parse known siblings independently, retaining conflicting same-topic
    # assertions rather than silently selecting one or treating it as unknown.
    if '、' in text:
        from api.domain.cooking_need import cooking_requirement_predicate
        parts = []
        for sibling in re.finditer(r'[^、]+', text):
            raw = sibling.group()
            predicate = raw.strip()
            low = sibling.start() + len(raw) - len(raw.lstrip())
            choice = cooking_requirement_predicate(predicate)
            if choice is not None:
                required, minimum = choice
                value = minimum.value if required and minimum else 'required' if required else 'none'
                parts.append((low, low + len(predicate), 'cooking', value))
                continue
            parts.extend((low + start, low + end, topic, value)
                for start, end, topic, value in composed_assertion_parts(predicate))
        return tuple(parts)
    paths = {0: ()}
    for start in range(len(text)):
        if start not in paths:
            continue
        for topic, value, pattern in patterns:
            match = pattern.match(text, start)
            if match is None or match.end() == start:
                continue
            end = match.end()
            parts = (*paths[start], (start, end, topic, value))
            if end == len(text):
                return parts
            # Conjunctions separate predicates, not arbitrary unknown phrases.
            separator = re.match(r'(?:\s*(?:、|以及|并且|而且|也|和|及|与|and)?\s*)', text[end:])
            next_start = end + separator.end()
            if next_start < len(text):
                paths.setdefault(next_start, parts)
    # Extend unsupported self/temporal grammar only AFTER the existing
    # whole-predicate parser, preserving its original exact actor spans.
    subject = re.match(r'(?:我自己|我本人|我们|本人|我)(?:(?:现在|目前|平时|入住时)\s*)*', text)
    if subject is not None:
        offset = subject.end()
        return tuple((0 if start == 0 else start + offset, end + offset, topic, value)
            for start, end, topic, value in composed_assertion_parts(text[offset:]))
    return ()


def accepted_living_choices(predicate):
    """Syntax for one acceptance operator over fully identified living objects.

    No actor/source authority is produced here. Consumers must prove the whole
    original occurrence before using these signed, field-specific predicates.
    """
    from api.domain.room_requirement_proof import BATH, LANDLORD, room_predicates
    keys = {BATH: 'private_bathroom', LANDLORD: 'landlord_resident'}
    values = {}
    for part in room_predicates(predicate):
        if part.operation == 'set' and part.field in keys:
            values.setdefault(keys[part.field], set()).add(part.value)
    return {key: next(iter(signed)) for key, signed in values.items() if len(signed) == 1}


def _without_cohabitation_objects(prefix):
    """Closed living/visitor objects are not attributed speech subjects.

    Mask only literal objects in fully parsed predicates. Unknown siblings,
    reported speech and every source/modality qualifier remain in place.
    This produces no actor or preference authority.
    """
    masked = list(prefix)
    from api.domain.room_requirement_proof import cohabitation_object_spans
    for low, high in cohabitation_object_spans(prefix):
        masked[low:high] = ' ' * (high-low)
    for clause in re.finditer(r'[^，,。；;!?！？\n]+', prefix):
        parts = composed_assertion_parts(clause.group())
        for low, high, topic, _ in parts:
            if topic != 'visitors':
                continue
            for obj in re.finditer('朋友', clause.group()[low:high]):
                start = clause.start() + low + obj.start()
                masked[start:start + len(obj.group())] = ' ' * len(obj.group())
    return ''.join(masked)


def _coordinated_negative_topics(text):
    """Shared negative verb, literal object list; never expanded source text."""
    match = re.fullmatch(r"(?:我(?:们)?(?:入住时)?|也)?(?:不(?:会)?带|没有)(?P<objects>.+)", text)
    if not match:
        return ()
    objects = re.split(r"以及|或者|和|与|及|或|、", match["objects"])
    topics = {"宠物": ("pets", "no_pets"), "访客": ("visitors", "not_required"),
              "朋友": ("visitors", "not_required"), "朋友回家": ("visitors", "not_required")}
    if len(objects) < 2 or any(word.strip() not in topics for word in objects):
        return ()
    return tuple(dict.fromkeys(topics[word.strip()] for word in objects))




def _without_negated_obligation(text):
    """A nonmandatory wish is not a negated fact; preserve every offset."""
    from api.domain.requirement_semantics import assertion_modality
    from api.domain.room_requirement_proof import optional_operator_spans
    masked = list(text)
    for start, end in (*assertion_modality(text).negated_obligation_spans, *optional_operator_spans(text)):
        masked[start:end] = ' ' * (end-start)
    # A closed denial of stranger bedroom-sharing is an actual signed choice,
    # not denial of every independent self assertion in the same sentence.
    # Mask ONLY that operator. Unknown suffixes, source actors, hypotheses and
    # all original evidence offsets remain available to the enclosing guard.
    for clause in re.finditer(r'[^，,。；;!?！？\n]+', text):
        shape = re.fullmatch(r'\s*(?:(?:我|我们)\s*)?(?:也|并且)?'
            r'(?P<operator>不是|并非)(?:分别|各自)?租'
            r'(?:整套(?:房(?:子)?)?|整间(?:房(?:间)?)?|床位)\s*', clause.group())
        if shape is not None:
            # A complete negative rental-object choice is an actual signed
            # preference, not retraction of a separate people predicate.
            # Unknown tails, people-denial, quotation and source scope remain.
            start, end = shape.span('operator')
            masked[clause.start()+start:clause.start()+end] = ' ' * (end-start)
        signed = re.fullmatch(r'\s*(?:(?:我|我们)(?:现在|目前)?\s*)?(?P<operator>不是)'
            r'(?:跟|和|与)(?:别人|陌生人)(?:搭房|搭床|共用卧室|合住卧室)\s*', clause.group())
        if signed is not None:
            start, end = signed.span('operator')
            masked[clause.start()+start:clause.start()+end] = ' ' * (end-start)
    return ''.join(masked)


_SELF_ACTORS = frozenset({'我', '我们', '本人', '自己', '我本人', '我自己'})


def _declaration_text(clause):
    """Parse an owned domain-edit wrapper without changing its evidence span.

    Only compositional report-act headers are grammar, not arbitrary colon
    suffixes. Callers still classify the complete ORIGINAL report, including
    source, quote, hypothetical and question prefixes surrounding this clause.
    """
    lead = r"(?:(?:请|先|现在|目前|这次|本次|只|仅|帮我|替我|我想|我要|我|麻烦)\s*)*"
    act = r"(?:保存|记下|记录|更新|更正|纠正|澄清|补充|说明|确认)"
    # A domain object is composed, not a list of complete phrases. Quantifiers
    # qualify information items here, never household occupancy or role identity.
    pointer = r"(?:(?:以下|如下|下面|下述|上述)\s*)?"
    determiner = r"(?:(?:我的|我们的)\s*)?(?:(?:这|那|本|该|这些|那些)\s*)?"
    number = r"(?:第)?(?:[一二两三四五六七八九十百0-9]+)"
    measure = r"(?:(?:" + number + r")?(?:项|条|份|个|次|点)\s*)?"
    attributes = r"(?:(?:实际|真正|当前|入住|租房|找房)\s*)*"
    noun = r"(?:更正|纠正|澄清|补充|说明|情况|信息|要求|需求|事实)"
    domain_object = pointer + determiner + measure + attributes + noun
    objects = r"(?:(?:一下|为)\s*)?(?:" + domain_object + r"|如下|以下)?\s*"
    text = clause.strip()
    # Nested owned edits remain bounded; a source/unknown header is never
    # skipped to reach an otherwise acceptable tenant phrase after its colon.
    for _ in range(3):
        own_report = re.match(
            r'(?:(?:现在|目前|这次|本次)\s*)*(?:我自己|我本人|我们|本人|我)'
            r'(?:(?:自己|本人|现在|目前|明确|亲自|实际|再次)\s*)*'
            r'(?:说|声明|确认|说明|补充|澄清)\s*[：:]\s*', text)
        if own_report is not None:
            text = text[own_report.end():]
            continue
        head = re.match(lead + act + objects + r"[：:]\s*", text)
        if head is None:
            break
        text = text[head.end():]
    return text


def _ambiguous_actor_target(target):
    return target is not None and bool(re.search(r"或者|还是|或|和|与|及|、|/|谁|哪(?:个|位|一)|[吗么嘛]$|\b(?:or|and|who|which)\b", target, re.IGNORECASE))


def _actor_target(clause):
    clause = _declaration_text(clause)
    # Subject-copular residence declares the same role as "入住人是X".
    # This parses only a literal target; the full original report still gates
    # ownership, uncertainty, quotation and competing role declarations.
    copular_role = re.fullmatch(r'(?P<target>[^，,。；;！!？?\n]{1,20}?)'
        r'(?:就|才)?(?:是|为)(?:实际|真正|当前)?入住(?:人|者)', clause.strip())
    if copular_role:
        return copular_role['target'].strip()
    # An explicit room beneficiary declares its intended resident, not the
    # poster's gender/job. Keep the complete report for source, uncertainty,
    # competing-role and current-actor validation in renter_declarations.
    beneficiary = re.fullmatch(
        r'(?:(?:但|但是|不过|现在|目前|这次|本次)\s*)*'
        r'(?:(?:(?:这|那|该|本)(?:间|个)?)?(?:房间|房)\s*)?'
        r'(?:是|改为|换为)?给(?P<target>[^，,。；;！!？?\n]{1,20}?)'
        r'(?:找(?:的)?|找(?:房|房间)(?:的)?|住)', clause.strip())
    if beneficiary:
        return beneficiary['target'].strip()
    # A closed self-residence assertion can anchor an adjacent bare gender.
    # Do not infer self from a relationship/name, a shared actor, or a room.
    resident = re.fullmatch(r"(?:(?:现在|目前|实际|实际上)\s*)*(?:就|只有)?(?P<target>我本人|我自己|我们|本人|自己|我)(?:一个人|独自)?(?:入住|独住|自己住|住)", clause.strip())
    if resident:
        return resident['target']
    # Copular residence has the same typed subject as subject-before-verb
    # residence; a current temporal modifier does not name another actor.
    copular = re.fullmatch(r'(?:(?:现在|目前|实际)\s*)*(?:是|改为|换为)'
        r'(?P<target>[^，,。；;！!？?\n]{1,20}?)(?:一个人|独自)?(?:入住|搬进去|居住)', clause.strip())
    if copular:
        return copular['target'].strip()
    exclusive_subject = re.fullmatch(r'(?P<target>[^，,。；;！!？?\n]{1,20}?)才(?:入住|住)', clause.strip())
    if exclusive_subject:
        return exclusive_subject['target'].strip()
    explicit = re.fullmatch(r"(?:(?:实际|真正|确实|现在|目前|实际上)\s*)*(?:入住|住)(?:的)?(?:人|者)?(?:的)?(?:是|为|改为|换为|改成)(?P<target>[^，,。；;！!？?\n]{1,20})", clause.strip())
    if explicit:
        target = explicit['target'].strip()
        # Apposition binds an actor reference, not an already contradictory
        # gender proposition masquerading as a different person's name.
        return None if re.search(r"女生|男生|女性|男性", target) else target
    if re.fullmatch(r"我(?:们)?(?:才是)?(?:实际)?入住(?:人|者)", clause.strip()):
        return '我'
    return None


def _without_poster_occupancy_denials(scope, target):
    """Only another explicit actor can coexist with negated poster occupancy."""
    if target is None or target in _SELF_ACTORS:
        return scope
    masked = list(scope)
    previous_actor = None
    previous_end = 0
    for clause in re.finditer(r"[^，,。；;！!\n]+", scope):
        text = clause.group().strip()
        # A bare contrast can omit "住" only for a closed person/relationship
        # noun. Arbitrary strings are not people: especially actuality
        # retractions, quantities and property predicates must stay negative.
        person = (r'(?:我本人|我自己|我们|本人|自己|我|你|你们|他|她|他们|她们|'
                  r'(?:(?:我|你|他|她|我们)的?)?(?:妹妹|姐姐|哥哥|弟弟|父亲|母亲|'
                  r'爸爸|妈妈|丈夫|妻子|先生|太太|配偶|伴侣|朋友|同事|家人|孩子|'
                  r'儿子|女儿|叔叔|阿姨|婶婶|舅舅|姑姑|伯伯|侄子|侄女|表哥|表弟|表姐|表妹))')
        contrast = re.fullmatch(r'(?:不是|并非)(?P<old>' + person + ')', text)
        if (previous_actor == target and contrast
                and re.fullmatch(r'\s*[，,]\s*', scope[previous_end:clause.start()])
                and contrast['old'].strip() != target
                and not _ambiguous_actor_target(contrast['old'])):
            # Adjacent copular contrast denies the old resident, not the
            # preceding explicitly assigned new one. Never strip a denial of
            # the new target, a remote negation or a numeric requirement.
            masked[clause.start():clause.end()] = ' ' * (clause.end()-clause.start())
        if re.fullmatch(r"(?:(?:不是|并非)(?:由)?(?:我|本人|我本人|我自己)(?:来)?(?:入住|住)|(?:我|本人|我本人|我自己)(?:并)?不(?:来)?(?:入住|住))", text):
            masked[clause.start():clause.end()] = ' ' * (clause.end()-clause.start())
        previous_actor = _actor_target(text)
        previous_end = clause.end()
    return ''.join(masked)

def unquoted_occurrence(source, start, end):
    """A selected occurrence cannot shed an opening quote in another clause."""
    closing = None
    pairs = {'“': '”', '「': '」', '『': '』', '‘': '’', '"': '"'}
    for offset, char in enumerate(source):
        if closing is not None:
            if start <= offset < end:
                return False
            if char == closing:
                closing = None
        elif char in pairs:
            if start <= offset < end:
                return False
            closing = pairs[char]
        if offset >= end:
            break
    return True


def assertion_retracted_by_reference(report, end):
    """Original-span retrospective scope, shared by needs and complete roles.

    Whole-report references (以上/上述) may qualify the preceding account. A
    demonstrative (这/那) qualifies only its immediately preceding assertion,
    never a different renter's older independent assertion across intervening
    statements. Qualifying source/past/hypothetical text is not a new need.
    """
    for later in re.finditer(r'[^，,。；;!?！？\n]+', report[end:]):
        qualifier = later.group().strip()
        reference = re.match(r'(?:(?:但|但是|不过|其实)\s*)?'
            r'(?P<reference>以上|上述|上面|前面|刚才|这(?:个|些)?|那(?:个|些)?)(?:的)?'
            r'(?:(?:这|那)(?:些|一)?(?:句|段|条|番)?(?:的)?)?'
            r'(?:情况|内容|描述|安排|说法|话|句|段)?(?:都|只|仅)?(?:是|来自|引用|转述|不代表)', qualifier)
        if reference is None:
            continue
        if (reference['reference'].startswith(('这', '那'))
                and not re.fullmatch(r'[\s，,。；;!?！？]*', report[end:end + later.start()])):
            continue
        if re.search(r'广告|房源|房东|屋主|例子|举例|假设|假如|虚构|以前|过去|之前|曾经|'
                r'(?:我(?:的)?)?(?:朋友|同事|亲戚)的(?:情况|需求|描述)|'
                r'不代表.{0,8}(?:实际|当前)', qualifier):
            return True
    return False


def owned_assertion_scope(report, start, end, *, actual_target=None, adopted_actor_anchor=None):
    """Full owned utterance scope; comma slicing never sheds attribution.

    This is not property evidence or identity inference. Negative preferences
    (不带访客) remain assertions; negated propositions (不是说...) do not.
    """
    if not unquoted_occurrence(report, start, end):
        return False
    from api.domain.rental_followthrough import source_passage_open
    if source_passage_open(report, start):
        return False
    return _owned_assertion_local_scope(report, start, end,
        actual_target=actual_target, adopted_actor_anchor=adopted_actor_anchor)


def _owned_assertion_local_scope(report, start, end, *, actual_target=None, adopted_actor_anchor=None):
    """Existing complete local provenance proof, excluding passage recursion.

    Passage restoration uses this same proof on its complete independent
    sentence. It is not an alternative public authorization path.
    """
    if not unquoted_occurrence(report, start, end):
        return False
    if assertion_retracted_by_reference(report, end):
        return False
    from api.domain.requirement_semantics import assertion_sentence_span
    left, right = assertion_sentence_span(report, start, end)
    # A new finite reported-speech actor owns its own following proposition,
    # not an independently complete preceding room predicate. Keep the source
    # text unchanged: prefix/quotation/conditional fences around the selected
    # predicate still run, and the reported clause itself is never admitted.
    from api.domain.room_requirement_proof import room_predicates
    if room_predicates(report[start:end]):
        following_speaker = re.search(r'[，,]\s*(?:他|她|屋主|房东|朋友|其他人|别人|有人)'
            r'(?:说|写|表示|提到)\s*(?=[“「『\"‘：:])', report[end:right])
        if following_speaker is not None:
            right = end + following_speaker.start()
    scope = report[left:right]
    prefix, current = report[left:start], report[start:end]
    # An explicitly named resident is not an omitted self subject. Residence
    # quantities can be literal while describing somebody else's household.
    # Only an already established actual target may bind such a name/relation.
    from api.domain.rental_language import (
        CURRENT_SPEAKER_FOCUS,
        NUMBER,
        inclusive_plural_speaker_subject,
        singular_speaker_subject,
    )
    from api.domain.renter_actor import singular_reference_compatible
    for residence_clause in re.finditer(r'[^，,。；;!?！？\n]+', current):
        resident = re.fullmatch(r'(?:(?:现在|目前|实际|实际上|当前|总共|一共|这次|本次)\s*)*'
            r'(?P<actor>.+?)' + NUMBER + r'\s*(?:个|位|名)?人\s*'
            r'(?:将|会|要)?(?:一起|共同)?(?:入住|居住|住)', residence_clause.group().strip())
        english_resident = re.fullmatch(r'(?P<actor>.+?)\s+(?:will\s+)?(?:live|lives|stay|stays)\s+alone',
            residence_clause.group().strip(), re.IGNORECASE)
        resident_actor = ((resident or english_resident)['actor'].strip()
                          if resident or english_resident else None)
        if resident_actor is not None:
            resident_actor = re.sub(r'^(?:(?:现在|目前|实际|实际上|当前|总共|一共|这次|本次)\s*)*',
                                    '', resident_actor).strip()
            # A disclosure verb is not a resident noun. A coordinated self
            # subject is checked by the existing subgroup/count proof below,
            # not reinterpreted as a foreign person named "我和".
            resident_actor = re.sub(r'^(?:先|再|现在)?(?:说明|补充说明|补充|确认|更正)(?:一下)?\s*',
                                    '', resident_actor).strip()
            focus = re.fullmatch(CURRENT_SPEAKER_FOCUS +
                r'(?P<speaker>我们|我(?:自己|本人)?|本人|自己)', resident_actor)
            if focus is not None:
                resident_actor = focus['speaker']
            elif inclusive_plural_speaker_subject(resident_actor):
                resident_actor = '我们'  # Apposition supplies no identity/count.
            elif (actual_target is not None and actual_target not in _SELF_ACTORS
                    and actual_target != 'self' and singular_reference_compatible(actual_target)) and re.fullmatch(
                    CURRENT_SPEAKER_FOCUS + r'(?:只有|仅有)?(?:他|她)', resident_actor):
                # Only the caller's already proved actual renter supplies the
                # pronoun referent. This never binds a new named resident.
                resident_actor = actual_target

            if re.fullmatch(r'(?:我(?:自己|本人)?|本人|自己)(?:和|与|跟)', resident_actor):
                resident_actor = None
        if (resident_actor
                and not singular_speaker_subject(resident_actor)
                and not re.fullmatch(r'我们|(?:我们)?(?:夫妻|情侣|两口子)|I|we',
                                     resident_actor, re.IGNORECASE)
                and resident_actor != actual_target):
            return False
    if adopted_actor_anchor is not None:
        # Only renter_assertion supplies a previously affirmed current actor
        # declaration; masking its prefix does not mask source/modality checks.
        a, b = adopted_actor_anchor
        if left <= a < b <= start:
            offset_a, offset_b = a-left, b-left
            prefix = prefix[:offset_a] + ' '*(offset_b-offset_a) + prefix[offset_b:]
    if re.search(r"假设|如果|比如|例如|是否|不是|并非|不确定|[?？“”「」『』\"]|\b(?:if|suppose|whether|not sure)\b", _without_negated_obligation(_without_poster_occupancy_denials(scope, actual_target)), re.IGNORECASE):
        return False
    attribution = r"广告|房源|房东|屋主|朋友|其他人|别人|(?<!其)他|她|有人|\b(?:advertisement|ad|listing|landlord|owner|friend|he|she|someone)\b"
    speech = r"说|写|注明|规定|要求|表示|提到|\b(?:said|says|states?|requires?|wrote|written)\b"
    # A nominalized postposed citation owns the preceding proposition; it is
    # not the independently quoted new speech act bounded above.
    if re.search(rf'[，,]\s*(?:{attribution})\s*(?:{speech})(?:的)?\s*$', report[end:right], re.IGNORECASE):
        return False
    if (re.match(rf"\s*(?:{attribution})\s*(?:要求|需要|requires?|needs?|wants?)", current, re.IGNORECASE)
            and adopted_actor_anchor is None):
        return False
    if re.search(r"广告|房源|(?:房东|屋主|朋友|其他人|别人|(?<!其)他|她|有人)(?:说|写|表示|提到)|\b(?:advertisement|ad|listing|(?:landlord|owner|friend|he|she|someone)\s+(?:said|says))\b", current, re.IGNORECASE):
        return False
    # An explicit independent behavior assertion after a property statement
    # can be owned; a source's continuing reported speech cannot.
    attribution_prefix = _without_cohabitation_objects(prefix)
    return not (re.search(attribution, attribution_prefix, re.IGNORECASE)
                and (re.search(speech, attribution_prefix, re.IGNORECASE)
                     or not re.match(r"我(?:们)?|\b(?:I|we)\b", current, re.IGNORECASE)))



def owned_assertion_clauses(report, *, actor_context=None):
    """Yield exact unquoted actual clauses with original character offsets."""
    cache = _projection_scope.get()
    key = ("clauses", report) if actor_context is None and isinstance(report, str) and len(report) <= 32768 else None
    if cache is not None and key is not None:
        if key in cache:
            yield from cache[key]
            return
        if len(cache) < 128:
            result = tuple(_uncached_owned_assertion_clauses(report))
            cache[key] = result
            yield from result
            return
    yield from _uncached_owned_assertion_clauses(report, actor_context=actor_context)


def _uncached_owned_assertion_clauses(report, *, actor_context=None):
    from api.domain.requirement_semantics import assertion_sentence_scopes
    for low, high in assertion_sentence_scopes(report):
        yield from _owned_sentence_assertion_clauses(report, low, high, actor_context=actor_context)


def _owned_sentence_assertion_clauses(report, low, high, *, actor_context=None):
    for match in re.finditer(r"[^，,]+", report[low:high]):
        text = match.group().strip()
        left = low + match.start() + len(match.group()) - len(match.group().lstrip())
        if not text:
            continue
        if actor_context is not None:
            from api.domain.renter_actor import renter_assertion
            actual = renter_assertion(report, left, left + len(text), actor_context=actor_context) is not None
        else:
            actual = owned_assertion_scope(report, left, left + len(text))
        if actual:
            yield text, left, left + len(text)



def nonself_occupant_report(report):
    for clause in re.finditer(r"[^，,。；;！!\n]+", report):
        target = _actor_target(clause.group())
        if (target is not None and target not in _SELF_ACTORS and not _ambiguous_actor_target(target)
                and owned_assertion_scope(report, clause.start(), clause.end(), actual_target=target)):
            return True
    return False

def _adjacent_occupant_attributions(report, index, *, target_only=False):
    """Actual actor plus closed adjacent apposition; no unowned bare gender."""
    self_context = re.compile(r"我(?:们)?在[^，,。；;\n]{1,45}(?:上课|读书|工作|上班)")
    gender_clause = re.compile(r"(?:是|为)?\s*(?:[一二两三四五六七八九十1-9]+(?:个|位|名))?(?P<gender>女生|男生|女性|男性)")
    clauses = tuple(re.finditer(r"[^，,。；;！!\n]+", report))
    for actor_clause, apposition_clause in pairwise(clauses):
        if not re.fullmatch(r"[，,]", report[actor_clause.end():apposition_clause.start()]):
            continue
        actor, apposition = actor_clause.group().strip(), apposition_clause.group().strip()
        target = _actor_target(actor)
        if _ambiguous_actor_target(target):
            continue
        if target is None and (target_only or not self_context.fullmatch(actor)):
            continue
        gender = gender_clause.fullmatch(apposition)
        if gender is None or not owned_assertion_scope(report, actor_clause.start(), apposition_clause.end(), actual_target=target):
            continue
        original = report[actor_clause.start():apposition_clause.end()]
        quote = original.strip()
        start = actor_clause.start() + len(original) - len(original.lstrip())
        yield UserChoiceEvidence(topic='occupant_gender', value='female' if gender['gender'].startswith('女') else 'male',
            quote=quote, span=(start, start+len(quote)), report_index=index)

def _occupant_descriptions(report, index, *, target_only=False):
    """Closed actual residential descriptions; landlord/source gender excluded."""
    count = r"(?:[一二两三四五六七八九十1-9]+(?:个|位|名))"
    predicate = r"(?:独住|单独住|自己住|同住|入住|住)"
    wrappers = r"\s*(?:(?:现在|目前|实际|实际上|确实|是|为)\s*)*"
    before = re.compile(wrappers + count + r"(?P<gender>女生|男生|女性|男性)\s*" + predicate + r"(?:单间|一间|一套|在一起)?")
    after = re.compile(wrappers + r"(?P<gender>女生|男生|女性|男性)\s*[，,、]?\s*(?:[一二两三四五六七八九十1-9]+(?:个)?人)\s*" + predicate + r"(?:单间|一间|一套|在一起)?")
    taint = re.compile(r"[?？]|吗|么|是否|能否|可以吗|假设|如果|比如|例如|不是|并非|广告|房源|屋主|房东|朋友说|他说|她说|有人|租客|曾经|以前|之前|[“”「」『』\"]")
    for sentence in re.finditer(r"[^。；;！!\n]+", report):
        text = sentence.group()
        # Later actual-occupant clauses are common after a role correction.
        # Prior attribution/conditional scope is never lost by taking a suffix.
        starts = (0, *(m.end() for m in re.finditer(r"[，,、]", text)))
        for offset in starts:
            for pattern in (before, after):
                match = pattern.match(text, offset)
                if not match:
                    continue
                end = match.end()
                # A continuation '是男生...' after the poster's self context
                # cannot reassign a different already-declared actual tenant.
                if (target_only and pattern is after and offset > 0
                        and re.match(r"\s*(?:是|为)", match.group())
                        and not re.search(r"(?:实际)?入住(?:人|者)?(?:的)?(?:是|为)我", text[:offset])):
                    continue
                # 住过/入住过 and past-tense descriptions are not actual occupancy.
                if re.match(r"过|曾|以前|之前", text[end:]):
                    continue
                clauses = re.split(r"[，,]", text[offset:], maxsplit=2)
                identity_scope = ",".join(clauses[:2]) if pattern is after else clauses[0]
                if (taint.search(_without_negated_obligation(text[:offset] + identity_scope))
                        or not owned_assertion_scope(report, sentence.start() + match.start(), sentence.start() + end)):
                    continue
                left = sentence.start() + match.start()
                quote = match.group().strip()
                left += len(match.group()) - len(match.group().lstrip())
                yield UserChoiceEvidence(topic="occupant_gender", value="female" if match["gender"] in {"女生", "女性"} else "male",
                    quote=quote, span=(left, left + len(quote)), report_index=index)
                break


def _owned_user_choice_evidence(reports=(), *, actor_context=None) -> tuple[UserChoiceEvidence, ...]:
    cache = _projection_scope.get()
    # Inherited actor proofs are identity-bearing and must always revalidate.
    # The unbound literal projection is pure, with immutable return records.
    key = (("choices", tuple(reports)) if actor_context is None
           and isinstance(reports, (tuple, list)) and all(isinstance(r, str) for r in reports)
           and sum(map(len, reports)) <= 32768 else None)
    if cache is not None and key is not None and key in cache:
        return cache[key]
    result = _uncached_user_choice_evidence(reports, actor_context=actor_context)
    if cache is not None and key is not None and len(cache) < 128:
        cache[key] = result
    return result


def _uncached_user_choice_evidence(reports=(), *, actor_context=None) -> tuple[UserChoiceEvidence, ...]:
    """Caller passes complete owned messages; snippets/notes are not inputs.

    Contradictory assertions remain unknown rather than silently selecting one.
    Requirements already materialized in PreferenceState take precedence later.
    """
    facts = []
    role_reset = max((i for i, report in enumerate(reports)
        if nonself_occupant_report(report) or (re.search(r"更正.{0,20}(?:入住|替|帮|不是我)|不是我(?:本人|自己)?(?:入住|住)|(?:替|帮|给)(?:妹妹|姐姐|哥哥|弟弟|朋友|家人).{0,8}(?:找|租|住)|入住(?:人|者)(?:改|换)|\b(?:not me|instead my (?:sister|brother|friend))\b", report, re.IGNORECASE)
        and not re.search(r"假设|如果|比如|例如|\b(?:if|suppose|example)\b|[?？]", report, re.IGNORECASE))), default=-1)
    for index, report in enumerate(reports):
        if index < role_reset:
            continue
        facts.extend(_occupant_descriptions(report, index, target_only=role_reset >= 0))
        facts.extend(_adjacent_occupant_attributions(report, index, target_only=role_reset >= 0))
        from api.domain.room_requirement_proof import (
            LANDLORD,
            room_requirement_evidence,
        )
        for proof in room_requirement_evidence(report, actor_context=actor_context):
            if proof.field == LANDLORD and proof.operation == 'set':
                facts.append(UserChoiceEvidence(topic='landlord_resident',
                    value='accept_restriction' if proof.value else 'refuse_restriction',
                    quote=report[slice(*proof.assertion_span)], span=proof.assertion_span, report_index=index))
        from api.domain.cooking_need import cooking_requirement_evidence
        for proof in cooking_requirement_evidence(report, actor_context=actor_context):
            if not proof.required or proof.minimum is not None:
                facts.append(UserChoiceEvidence(topic="cooking", value=proof.minimum.value if proof.required else "none",
                    quote=report[slice(*proof.span)], span=proof.span, report_index=index))
        for text, left, _ in owned_assertion_clauses(report, actor_context=actor_context):
            coordinated = _coordinated_negative_topics(text)
            if coordinated:
                for topic, value in coordinated:
                    facts.append(UserChoiceEvidence(topic=topic, value=value, quote=text,
                        span=(left, left + len(text)), report_index=index))
                continue
            for start, end, topic, value in composed_assertion_parts(text):
                if topic not in {'cooking', 'landlord_resident'}:
                    facts.append(UserChoiceEvidence(topic=topic, value=value, quote=text[start:end],
                        span=(left + start, left + end), report_index=index))
    return tuple(facts)


def asserted_user_choice_topics(reports=()):
    """Signed current topics, including contradictory values, not fake answers."""
    return frozenset(f.topic for f in _owned_user_choice_evidence(reports))


def project_user_choices(reports=(), *, actor_context=None) -> tuple[UserChoiceEvidence, ...]:
    """Newest owned report wins by topic; contradiction within it stays unknown.

    A later quoted, hypothetical or source-attributed message has no authority
    to supersede a prior assertion. Role reset is applied before precedence.
    """
    facts = _owned_user_choice_evidence(reports, actor_context=actor_context)
    latest = {topic: max(f.report_index for f in facts if f.topic == topic)
              for topic in {f.topic for f in facts}}
    current = tuple(f for f in facts if f.report_index == latest[f.topic])
    conflicting = {topic for topic in latest
                   if len({f.value for f in current if f.topic == topic}) > 1}
    return tuple({f.topic: f for f in current if f.topic not in conflicting}.values())
