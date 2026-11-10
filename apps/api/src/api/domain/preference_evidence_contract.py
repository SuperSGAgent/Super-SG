"""Reject source/proposal contradictions; never extract or rewrite a need."""
import re
from dataclasses import dataclass

from api.domain.preferences import (
    ROOM_BOOLEAN_FIELDS,
    PreferencePatchError,
    PreferenceStrength,
    explicit_strength,
)
from api.domain.preferences import PreferenceField as F
from api.domain.rental_language import commute_minutes
from api.domain.requirement_semantics import requirement_clauses


def window_requirement(value):
    return bool(re.fullmatch(
        r"(?:最好|希望|优先|尽量|需要|必须|想要)?(?:有窗(?:户)?|带窗|窗户)(?:最好|优先|更好|比较好|加分)?|"
        r"(?:prefer(?:ably)?\s+)?(?:with\s+)?(?:a\s+)?windows?", str(value).strip(), re.IGNORECASE))


_ACTUAL_NUMERIC_FIELDS = {F.BUDGET_MAX_MONTHLY_SGD, F.BUDGET_TARGET_MONTHLY_SGD,
                          F.TWO_OCCUPANT_BUDGET, F.HOUSEHOLD_OCCUPANTS}
_CONDITIONAL = re.compile(r"假设|假設|如果|假如|要是|比如|例如|示例|举例|\b(?:if|suppose|hypothetically|hypothetical|example)\b", re.IGNORECASE)
_REPORTED = re.compile(r"(?:广告|房源)(?:中|里|上|原文|写|说|称|表示|注明|标注|规定|描述|报价|价格|月租|租金|是|只|仅|限|招|[:：])|(?:房东|屋主|朋友|他|她|有人)(?:说|写|表示|提到)|\b(?:ads?|advertisement|listing|landlord|owner|friend|he|she|someone)\s+(?:said|says|states?|requires?)\b", re.IGNORECASE)
_UNASSERTED = re.compile(r"不是|并非|不确定|未确定|还没确定|还没决定|可能|也许|或许|是否|要不要|[吗么？?]|\b(?:maybe|might|whether|would|could|isn't|aren't|not my|not our|not the actual|is not|are not)\b", re.IGNORECASE)
_STRONG_BOUNDARY = re.compile(r"[。；;!?！？\n]|\.(?=\s|$)")


@dataclass(frozen=True)
class NumericAssertionScope:
    text: str
    span: tuple[int, int]
    actual: bool


def numeric_assertion_scopes(source, *, monetary_bounds=False):
    """Original clause ownership; conditional/source scope survives clipping.

    This does not extract or change values. An actual clause before an unrelated
    hypothetical remains actual, while its consequent cannot shed the condition.
    """
    scopes = []
    cursor = 0
    conditional = reported = False
    quoted = False
    quote_end = 0
    for clause in requirement_clauses(source):
        start = source.index(clause, cursor)
        end = start + len(clause)
        if _STRONG_BOUNDARY.search(source[cursor:start]):
            conditional = reported = False
        # Quotation ownership crosses sentence boundaries as well as commas.
        for pos, char in enumerate(source[quote_end:end], quote_end):
            if char in '“「『':
                quoted = True
            elif char in '”」』':
                quoted = False
            elif char == '"':
                quoted = not quoted
        quote_end = end
        conditional = conditional or bool(_CONDITIONAL.search(clause))
        reported = reported or bool(_REPORTED.search(clause))
        questioned = bool(re.match(r"\s*[?？]", source[end:]))
        denied_quantity = re.search(r"\bnot\s+(?=(?:(?:S\$|SGD|\$)\s*)?[0-9])", clause, re.IGNORECASE)
        unasserted = any(not (monetary_bounds and match.group().lower() in {"is not", "are not", "isn't", "aren't"}
            and re.match(r"\s+(?:more|greater|higher)\s+than\b", clause[match.end():], re.IGNORECASE))
            for match in _UNASSERTED.finditer(clause))
        actual = not (conditional or reported or quoted or questioned or denied_quantity
                      or re.search(r'[“”「」『』"]', clause) or unasserted)
        scopes.append(NumericAssertionScope(clause, (start, end), actual))
        cursor = end
    return tuple(scopes)


@dataclass(frozen=True)
class CoResidentCardinality:
    relation_present: bool
    count: int | None = None


def _co_resident_count(clause):
    """Cardinality of explicit coordinated human residents, not any companion.

    Residence binds the group; each bounded person noun has singular or stated
    cardinality. Unknown, nonhuman, disjunctive or incomplete groups provide no
    proof. The result validates the proposed count, never replaces that proposal.
    """
    from api.domain.rental_language import NUMBER, literal_number
    from api.domain.rental_user_choices import _declaration_text
    clause = _declaration_text(clause).strip()
    # '... is ... and I live alone' coordinates finite assertions, not people.
    # Keep that independent residence assertion distinct from 'my partner and
    # I ...', whose left-hand side is a person noun without a finite predicate.
    boundaries = list(re.finditer(r"\band\s+(?=I\b)", clause, re.IGNORECASE))
    if boundaries:
        boundary = boundaries[-1]
        if re.search(r"\b(?:is|are|was|were|have|has|costs?|equals?)\b", clause[:boundary.start()], re.IGNORECASE):
            clause = clause[boundary.end():]
    human_en = r"(?:partner|spouse|wife|husband|girlfriend|boyfriend|mother|father|parent|brother|sister|child|son|daughter|roommate|flatmate|friend)"
    human_zh = r"(?:伴侣|配偶|妻子|丈夫|女友|男友|妈妈|母亲|爸爸|父亲|家长|哥哥|弟弟|姐姐|妹妹|孩子|儿子|女儿|室友|朋友)"

    def participant(text):
        text = text.strip()
        if re.fullmatch(r"I|我", text, re.IGNORECASE):
            return 1
        people = re.fullmatch(r"(?P<n>" + NUMBER + r")\s*(?:个人|人|people|persons?|occupants?)", text, re.IGNORECASE)
        if people is not None:
            value = literal_number(people['n'])
            if value is not None and value.is_integer() and 1 <= value <= 20:
                return int(value)
        en = re.fullmatch(r"(?:(?:my|our|a|an|one)\s+)?" + human_en, text, re.IGNORECASE)
        zh = re.fullmatch(r"(?:我的|我们的)?" + human_zh, text)
        if en or zh:
            return 1
        counted = re.fullmatch(r"(?:(?:my|our)\s+)?(?P<n>" + NUMBER + r")\s+(?:" + human_en + r")s", text, re.IGNORECASE)
        if counted is None:
            counted = re.fullmatch(r"(?:我的|我们的)?(?P<n>" + NUMBER + r")\s*(?:位|个|名)?" + human_zh, text)
        if counted is not None:
            value = literal_number(counted['n'])
            if value is not None and value.is_integer() and 1 <= value <= 20:
                return int(value)
        return None

    auxiliary = r"(?:(?:am|are|will|shall|am going to|are going to)\s+)?"
    residence = r"(?:move|moving|live|living|stay|staying|reside|residing|occupy|occupying)(?:\s+in)?"
    alone = re.fullmatch(r"I\s+" + auxiliary + residence + r"\s+alone", clause, re.IGNORECASE)
    if alone:
        return CoResidentCardinality(True, 1)
    with_group = re.fullmatch(r"I\s+" + auxiliary + residence + r"\s+with\s+(?P<group>.+)", clause, re.IGNORECASE)
    if with_group:
        group = 'I and ' + with_group['group']
    else:
        subject = re.fullmatch(r"(?P<group>.+?)\s+" + auxiliary + residence
            + r"(?:\s+(?:in|into|at)\s+[^,;.!?]{1,100}|\s+(?:the|a|our|same)\s+room)?", clause, re.IGNORECASE)
        if subject and re.search(r"\band\b", subject['group'], re.IGNORECASE):
            group = subject['group']
        else:
            subject = re.fullmatch(r"(?P<group>.+?(?:和|跟|与|及|以及).+?)(?:一起|共同)?(?:入住|合住|居住|住)"
                r"(?:同一(?:间|套)(?:房间|房子|房|公寓))?", clause)
            if subject is None:
                # An unresolved residence coordination cannot promote a
                # successfully parsed subgroup into the whole household.
                present = bool(re.search(r"\bI\b.{0,100}\b(?:and|with)\b.{0,100}\b(?:live|living|move|moving|stay|staying|occupy|occupying)\b|"
                    r"\bI\b.{0,50}\b(?:live|living|move|moving|stay|staying|occupy|occupying)\b.{0,30}\bwith\b|"
                    r".{1,30}(?:和|跟|与|及|以及).{0,100}(?:入住|合住|居住|住)", clause, re.IGNORECASE))
                return CoResidentCardinality(present)
            group = subject['group']
    members = re.split(r"\s+and\s+|以及|和|跟|与|及|、", group, flags=re.IGNORECASE)
    counts = [participant(member) for member in members]
    return CoResidentCardinality(True,
        sum(counts) if len(counts) >= 2 and all(count is not None for count in counts) else None)


def _actual_value_in_mixed_scope(op, clause):
    """A whole-message quote cannot borrow a different world's quantity."""
    from api.domain.rental_language import NUMBER, household_counts, literal_number
    if op.op == 'remove':
        topic = r"人数|入住|住几人|occupants|people" if op.field == F.HOUSEHOLD_OCCUPANTS else r"预算|月租|租金|budget|rent"
        return bool(re.search(topic, clause, re.IGNORECASE)
                    and re.search(r"取消|清除|删除|移除|不需要|不要求|不再保留|remove|clear|cancel", clause, re.IGNORECASE))
    if op.field == F.HOUSEHOLD_OCCUPANTS:
        composed = _co_resident_count(clause)
        if composed.relation_present:
            return op.value == composed.count
        if op.value in household_counts(clause):
            return True
        # Public evidence clauses can span several sentences. Prove the
        # proposed count from this actual assertion, not from the broad quote's
        # later conditional people count. A first-person residence predicate
        # plus 'alone' literally denotes one occupant, unlike an arbitrary
        # actual prefix or 'alone' in an unrelated activity.
        if op.value == 1 and re.search(
                r"\bI\s+(?:am\s+(?:moving|living|staying)|(?:move|live|stay))"
                r"\s+(?:in\s+)?alone\b", clause, re.IGNORECASE):
            return True
        matches = re.finditer(NUMBER + r"\s*(?:个|位|名)?(?:男生|女生|男性|女性)", clause, re.IGNORECASE)
        return any(literal_number(re.match(NUMBER, m.group(), re.IGNORECASE).group()) == op.value for m in matches)
    if re.fullmatch(r"\s*[0-9,.]+\s*", clause):
        return literal_number(clause.strip().replace(',', '')) == op.value
    # Associate the amount with the monetary predicate, not another count or
    # address in the same actual clause. Derived/unclear mixed-world values need
    # their own exact actual clause rather than borrowing a different quantity.
    amount = r"(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|" + NUMBER + r")"
    amounts = re.finditer(r"(?:预算|月租|租金|budget|rent|SGD|S\$|[$])[^0-9零〇一二两三四五六七八九十百]{0,32}(?P<amount>" + amount + r")", clause, re.IGNORECASE)
    return any(literal_number(m['amount'].replace(',', '')) == op.value for m in amounts)


def household_evidence_text(op, source, *, pending_question_fields=(), actor_context=None):
    """Prove the proposed people dimension, never infer a replacement count.

    A clipped actor quote may rely on another actual people-count clause in the
    same report. Keep their contiguous original span; unrelated item/room/money
    quantities and reported or hypothetical counts cannot supply this proof.
    """
    from api.domain.rental_language import (
        literal_number,
        neutral_resident_count,
        singular_speaker_subject,
        sole_room_use,
    )
    if op.field != F.HOUSEHOLD_OCCUPANTS or op.op != 'set':
        return op.evidence_text
    if (re.fullmatch(r"\s*[0-9一二两三四五六七八九十]+\s*", source)
            and tuple(pending_question_fields) == (F.HOUSEHOLD_OCCUPANTS,)
            and literal_number(source.strip()) == op.value):
        return source
    scopes = numeric_assertion_scopes(source)
    if op.value == 1:
        # Explicitly sharing THIS bedroom refutes exclusive occupancy, whatever
        # the other person's noun/name. A different room, unit or mere visit
        # does not. The full original source supplies quotation/modality scope.
        same_room = re.compile(r'(?P<action>合住|同住|共用|共享|同用|入住|居住|住)(?:在|进)?'
            r'(?:同一|这(?:一)?|该|本)(?:间|个)?(?:卧室|房间|房)')
        for scope in scopes:
            if not scope.actual:
                continue
            for sharing in same_room.finditer(scope.text):
                prefix = scope.text[:sharing.start()]
                if (sharing['action'] in {'入住', '居住', '住'}
                        and singular_speaker_subject(prefix)):
                    continue
                negative = re.search(r'(?:不|没|未)(?:会|再|想|要|能|接受|打算|准备|来|在|一起)*'
                    r'(?:(?:和|与|跟)[^，,。；;!?！？\n]{1,16})?$', prefix)
                if negative is not None and not re.search(r'不|没|未|并非', prefix[:negative.start()]):
                    continue
                if prefix.strip():
                    raise PreferencePatchError('another resident shares the requested bedroom',
                        path='patch.operations.evidence_text', reason='ungrounded_household_count', field=op.field)
    if op.value == 1 and sole_room_use(op.evidence_text) and not sole_room_use(source):
        raise PreferencePatchError('exclusive room use cannot clip a denied or additional resident',
            path='patch.operations.evidence_text', reason='ungrounded_household_count', field=op.field)
    proof = [scope for scope in scopes if scope.actual
             and _actual_value_in_mixed_scope(op, scope.text)]
    if not proof:
        raise PreferencePatchError('household quantity needs an actual people-count assertion',
            path='patch.operations.evidence_text', reason='ungrounded_household_count', field=op.field)
    start = source.find(op.evidence_text)
    end = start + len(op.evidence_text)
    from api.domain.rental_user_choices import owned_assertion_scope
    from api.domain.renter_actor import (
        DeclarationStatus,
        renter_assertion,
        renter_declarations,
    )
    declarations = renter_declarations(source)
    selected_role = any(start <= declaration.span[0] and declaration.span[1] <= end
        and declaration.status != DeclarationStatus.NONACTUAL
        for declaration in declarations)
    current_role = max((declaration for declaration in declarations
                        if declaration.status != DeclarationStatus.NONACTUAL),
                       key=lambda declaration: declaration.span, default=None)
    # Explicitly past quantities before a replacement role do not contradict
    # its current count. Do not discard unqualified competing declarations:
    # they remain conflicts, even if a later self claim follows a poster denial.
    current_scopes = [scope for scope in scopes if current_role is None
        or scope.span[1] > current_role.span[0]
        or not re.match(r'\s*(?:之前|以前|曾经|过去|原先|先前|当时|'
                        r'previously\b|formerly\b|in the past\b|used to\b)',
                        scope.text, re.IGNORECASE)]
    proof = [scope for scope in proof if current_role is None
             or scope.span[1] >= current_role.span[1]]
    if not proof:
        raise PreferencePatchError('household quantity needs a current people-count assertion',
            path='patch.operations.evidence_text', reason='ungrounded_household_count', field=op.field)
    # A subject-neutral count can depend on the immediately preceding actual
    # role, even when its coordinated names cannot establish a unique identity.
    # No intervening subject or later role replacement may supply that link.
    neutral_role_count = (current_role is not None
        and neutral_resident_count(op.evidence_text) == op.value
        and current_role.span[1] <= start
        and re.fullmatch(r'[\s。；;，,]*', source[current_role.span[1]:start]))
    current_role_dependency = (current_role is not None
        and owned_assertion_scope(source, *current_role.span)
        and (start <= current_role.span[0] and current_role.span[1] <= end or neutral_role_count)
        # The count must belong to this role epoch, not the prior household.
        and any(scope.span[1] >= current_role.span[1] for scope in proof)
        and owned_assertion_scope(source, start, end))
    # A model may quote the complete message, including an independent source
    # request. Prove its contained people predicate against the ORIGINAL full
    # report rather than demanding that every word of that carrier be a people
    # assertion. Source/quotation/postposed qualifiers still govern each proof.
    selected_count_proof = any(start < scope.span[1] and scope.span[0] < end
        and (renter_assertion(source, *scope.span, actor_context=actor_context) is not None
             or current_role is not None
             and neutral_resident_count(scope.text) == op.value
             and current_role.span[1] <= scope.span[0]
             and re.fullmatch(r'[\s。；;，,]*', source[current_role.span[1]:scope.span[0]])
             and owned_assertion_scope(source, *current_role.span)
             and owned_assertion_scope(source, *scope.span))
        for scope in proof)
    # An immediately adjacent demographic apposition may point back to the
    # explicit owned total, e.g. 我们一家三口，两名成人一个孩子. Preserve
    # both verbatim spans; never sum unrelated people elsewhere in the report.
    composition_link = None
    components = re.fullmatch(r'\s*([一二两三四五六七八九十0-9]+)(?:名|个|位)?成人\s*'
        r'(?:和|与|及)?\s*([一二两三四五六七八九十0-9]+)(?:名|个|位)?(?:孩子|儿童|小孩)\s*', op.evidence_text)
    if components:
        from api.domain.rental_language import literal_number
        total = sum(literal_number(value) or 0 for value in components.groups())
        if total == op.value:
            composition_link = next((scope for scope in proof
                if scope.span[1] <= start
                and re.fullmatch(r'[\s，,]*', source[scope.span[1]:start])
                and renter_assertion(source, *scope.span, actor_context=actor_context) is not None), None)
    # A current role can leave identity ambiguous while an independent actual
    # people-count clause is exact. This proves only the quantity dependency,
    # never an actor identity or permission to inherit that actor's attributes.
    if not current_role_dependency and not selected_count_proof and composition_link is None:
        raise PreferencePatchError('selected household evidence is not an owned current assertion',
            path='patch.operations.evidence_text', reason='nonactual_requirement_evidence', field=op.field)
    if any(scope.actual and any(_actual_value_in_mixed_scope(
            op.model_copy(update={'value': count}), scope.text) for count in range(1, 21) if count != op.value)
            for scope in current_scopes):
        raise PreferencePatchError('household count outside selected quote is ambiguous',
            path='patch.operations.evidence_text', reason='ungrounded_household_count', field=op.field)
    selected = [scope for scope in scopes if scope.span[0] < end and start < scope.span[1]]
    if any(scope.actual and any(_actual_value_in_mixed_scope(
            op.model_copy(update={'value': count}), scope.text) for count in range(1, 21) if count != op.value)
            for scope in selected):
        raise PreferencePatchError('selected household evidence contains competing people counts',
            path='patch.operations.evidence_text', reason='ungrounded_household_count', field=op.field)
    if composition_link is not None:
        return source[composition_link.span[0]:end]
    if (_actual_value_in_mixed_scope(op, op.evidence_text)
            or any(start <= scope.span[0] and scope.span[1] <= end for scope in proof)):
        return op.evidence_text
    if not selected or not all(scope.actual for scope in selected):
        raise PreferencePatchError('selected household evidence is not actual',
            path='patch.operations.evidence_text', reason='nonactual_requirement_evidence', field=op.field)
    # Only a selected residence-role declaration can require a separate count
    # dependency. An unrelated size, rent or amenity quote is not a clipped
    # people predicate, even when the report also contains a valid count.
    # Role identity is not adopted here: an explicit pair can have an exact
    # count while its identity still needs the actor binder's separate proof.
    if not selected_role:
        raise PreferencePatchError('selected household evidence has no people predicate',
            path='patch.operations.evidence_text', reason='ungrounded_household_count', field=op.field)
    nearest = min(proof, key=lambda scope: abs(scope.span[0] - start))
    return source[min(start, nearest.span[0]):max(end, nearest.span[1])]


def validate_actual_numeric_evidence(op, index, source, *, pending_question_fields=(), actor_context=None):
    if op.field not in _ACTUAL_NUMERIC_FIELDS:
        return
    # Preserve the prior nonactual diagnostic before dimensional validation.
    scopes = numeric_assertion_scopes(source, monetary_bounds=op.field != F.HOUSEHOLD_OCCUPANTS)
    occurrences = tuple(re.finditer(re.escape(op.evidence_text), source))
    valid = bool(occurrences)
    for occurrence in occurrences:
        selected = [s for s in scopes if s.span[0] < occurrence.end() and occurrence.start() < s.span[1]]
        if not selected or not any(s.actual for s in selected) or not all(s.actual for s in selected) and not any(
                s.actual and _actual_value_in_mixed_scope(op, s.text) for s in selected):
            valid = False
    if not valid:
        raise PreferencePatchError('numeric requirement needs an actual owned assertion, not a conditional, reported, negated or uncertain claim',
            path=f'patch.operations.{index}.evidence_text', reason='nonactual_requirement_evidence', field=op.field)
    # Reject a known denied amount without making the literal recognizer the
    # authority for every model-understood budget expression (e.g. 一千六).
    if (op.op == 'set' and op.field != F.HOUSEHOLD_OCCUPANTS
            and any(not scope.actual and _actual_value_in_mixed_scope(op, scope.text) for scope in scopes)):
        for occurrence in occurrences:
            if not any(scope.actual and scope.span[0] < occurrence.end()
                    and occurrence.start() < scope.span[1]
                    and _actual_value_in_mixed_scope(op, scope.text) for scope in scopes):
                raise PreferencePatchError('denied budget quantity needs matching selected actual evidence',
                    path=f'patch.operations.{index}.evidence_text', reason='numeric_requirement_evidence_mismatch', field=op.field)
    household_evidence_text(op, source, pending_question_fields=pending_question_fields, actor_context=actor_context)


def current_literal_budget_argument(op, source, *, actor_context=None, evidence_clause_index=None):
    """Narrow optional prerequisite proof, not general budget interpretation.

    A current monetary amount must belong to the actual renter's fully covered
    budget/rent predicate. A friend's budget or an amount in an unrelated
    actual clause cannot supply it. This validates a model-proposed value;
    it never extracts, defaults, rewrites or commits one.
    """
    from api.domain.rental_language import NUMBER
    from api.domain.renter_actor import renter_assertion
    selected = (0, len(source))
    if evidence_clause_index is not None:
        from api.domain.conversation_agent import source_clauses
        clauses = source_clauses(source)
        if type(evidence_clause_index) is not int or not 0 <= evidence_clause_index < len(clauses):
            return False
        cursor = 0
        for index, clause in enumerate(clauses):
            low = source.index(clause, cursor)
            cursor = low + len(clause)
            if index == evidence_clause_index:
                selected = (low, cursor)
                break
    if op.evidence_text != source[slice(*selected)]:
        return False
    amount = r'(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|' + NUMBER + r')'
    current = r'(?:(?:现在|目前|这次|这轮|总共|每月|每个月|合计)\s*)*'
    topic = r'(?:(?:房间|卧室|整间房)(?:的)?(?:基础|基本)?(?:月租|租金|房租)|(?:基础|基本)?(?:预算|月租|租金|房租))'
    operator = r'(?:(?:是|为|有|定为|确定为|确定了|确定|上限(?:是|为)?|最多|最高|不超过|不高于|不多于|每月|每个月|总共|合计)\s*)*'
    lead = r'(?:(?:预算|月租)(?:现在|目前)?(?:已)?(?:确定了|确定|定了)\s*[:：]\s*)?'
    zh = lead + r'(?:的)?' + current + topic + operator + amount + r'\s*(?:新币|新元|SGD|S\$|元)?(?:每月|/月|一个月)?'
    en = r'(?:(?:my|our|the)\s+)?(?:monthly\s+)?(?:budget|rent)\s+(?:(?:is|will be|at most|up to|no more than|SGD|S\$)\s*)*' + amount + r'(?:\s*(?:SGD|per month|monthly))?'
    for scope in numeric_assertion_scopes(source, monetary_bounds=True):
        if (not scope.actual or not selected[0] <= scope.span[0] < scope.span[1] <= selected[1]
                or not _actual_value_in_mixed_scope(op, scope.text)):
            continue
        actor = renter_assertion(source, *scope.span, actor_context=actor_context)
        if actor is not None and re.fullmatch(r'(?:' + zh + '|' + en + ')',
                source[slice(*actor.predicate_span)].strip(), re.IGNORECASE):
            return True
    return False


def _outside_quotation(source, start, end):
    from api.domain.rental_user_choices import unquoted_occurrence
    return unquoted_occurrence(source, start, end)


def _room_choice(field, predicate, *, pending_question_fields=()):
    """Signed field predicate only: validate a proposal, never create a delta."""
    from api.domain.room_requirement_proof import FIELDS, room_predicates
    if field.value in FIELDS:
        values = {p.value for p in room_predicates(predicate)
                  if p.field == field.value and p.operation == 'set'}
        return next(iter(values)) if len(values) == 1 else None
    from api.domain.cooking_need import cooking_requirement_predicate
    if field == F.COOKING_REQUIRED:
        choice = cooking_requirement_predicate(predicate)
        return choice[0] if choice is not None else None
    if field == F.TWO_OCCUPANTS_REQUIRED:
        from api.domain.rental_language import household_counts
        counts = household_counts(predicate)
        return next(iter(counts)) == 2 if len(counts) == 1 and counts <= {1, 2} else None
    return None


def validate_room_boolean_evidence(op, index, source, *, pending_question_fields=(), actor_context=None):
    if op.field not in ROOM_BOOLEAN_FIELDS:
        return
    from api.domain.room_requirement_proof import FIELDS, room_requirement_evidence
    if op.field.value in FIELDS:
        field_proofs = [p for p in room_requirement_evidence(source, actor_context=actor_context)
                  if p.field == op.field.value]
        proofs = [p for p in field_proofs if p.operation == op.op]
        # A current same-actor removal cannot disappear merely because this
        # proposal selected an earlier SET. It vetoes the conflicting set; it
        # does not execute a removal or grant another field/goal permission.
        conflicts = field_proofs if op.op == 'set' else proofs
        occurrences = tuple(re.finditer(re.escape(op.evidence_text), source))
        for occurrence in occurrences:
            selected = [p for p in proofs
                        if occurrence.start() <= p.span[0] and p.span[1] <= occurrence.end()]
            matching = [p for p in selected if p.value == op.value]
            if not matching:
                break
            # The selected predicate cannot cherry-pick one side of the same
            # current actor's contradictory signed assertions elsewhere in the
            # original report. Topic/source/actor guards already ran on each.
            # Accepting shared facilities and preferring a private bath are
            # compatible, but only as an explicitly SOFT positive bonus. The
            # signed relation is retained by the same actor proof, not guessed
            # from a clipped quotation. Every other conflict stays unresolved.
            bath_bonus = (op.field == F.PRIVATE_BATHROOM_REQUIRED and op.value is True
                and op.strength == PreferenceStrength.SOFT
                and all(other.relation == 'shared_bath' if other.value is False else
                    other.value is True and explicit_strength(source[slice(*other.predicate_span)]) == (PreferenceStrength.SOFT, False)
                    for other in conflicts if any(other.actor == proof.actor for proof in matching)))
            if not bath_bonus and ({p.value for p in selected} != {op.value}
                    or any(other.actor == proof.actor and other.value != proof.value
                        for proof in matching for other in conflicts)):
                break
            for proof in matching:
                strength, conflict = explicit_strength(source[slice(*proof.predicate_span)])
                if op.op == 'set' and (conflict or op.value is True
                        and strength is not None and op.strength != strength):
                    raise PreferencePatchError('explicit room requirement strength disagrees',
                        path=f'patch.operations.{index}.strength', reason='explicit_strength_mismatch', field=op.field)
        else:
            if occurrences:
                return
        raise PreferencePatchError('room requirement needs an actual matching subject and signed assertion',
            path=f'patch.operations.{index}.value', reason='room_requirement_evidence_mismatch', field=op.field)
    if op.op != 'set':
        return
    from api.domain.cooking_need import cooking_requirement_evidence
    from api.domain.rental_user_choices import _declaration_text, owned_assertion_scope
    from api.domain.renter_actor import renter_assertion
    proofs = []
    if op.field == F.COOKING_REQUIRED:
        proofs = [(proof.span, proof.required) for proof in cooking_requirement_evidence(source, actor_context=actor_context)
            if _outside_quotation(source, *proof.span)]
    else:
        cursor = 0
        previous = None
        for clause in requirement_clauses(source):
            start = source.index(clause, cursor); end = start + len(clause); cursor = end
            if not _outside_quotation(source, start, end):
                previous = None
                continue
            actor = renter_assertion(source, start, end, actor_context=actor_context)
            declared = _declaration_text(clause)
            predicate = declared if declared != clause or actor is None else source[slice(*actor.predicate_span)]
            # Bare predicates may inherit only a proven adjacent renter actor.
            if actor is None and (previous is None or not re.fullmatch(r'\s*[，,]\s*', source[previous[1]:start])
                    or not owned_assertion_scope(source, start, end,
                        actual_target=previous[2], adopted_actor_anchor=previous[:2])):
                previous = None
                continue
            choice = _room_choice(op.field, predicate, pending_question_fields=pending_question_fields)
            if choice is None and actor is not None:
                choice = _room_choice(op.field, clause, pending_question_fields=pending_question_fields)
            if choice is not None:
                proofs.append(((start, end), choice))
            if actor is not None and any(_room_choice(field, predicate) is not None for field in ROOM_BOOLEAN_FIELDS):
                previous = (start, end, actor.actor)
            else:
                previous = None
    occurrences = tuple(re.finditer(re.escape(op.evidence_text), source))
    for occurrence in occurrences:
        selected = [(span, value) for span, value in proofs
            if occurrence.start() <= span[0] and span[1] <= occurrence.end()]
        if not selected or {value for _, value in selected} != {op.value}:
            break
        for span, _ in selected:
            strength, conflict = explicit_strength(source[slice(*span)])
            if conflict or op.value is True and strength is not None and op.strength != strength:
                raise PreferencePatchError('explicit room requirement strength disagrees',
                    path=f'patch.operations.{index}.strength', reason='explicit_strength_mismatch', field=op.field)
    else:
        if occurrences:
            return
    raise PreferencePatchError('room requirement needs an actual matching subject and signed assertion',
        path=f'patch.operations.{index}.value', reason='room_requirement_evidence_mismatch', field=op.field)


def validate_no_pet_occurrence(op, index, source, *, actor_context=None):
    if op.field != F.HOUSEHOLD_PETS or op.op != 'set' or str(op.value).casefold() != 'none':
        return
    from api.domain.rental_user_choices import project_user_choices
    proofs = [fact for fact in project_user_choices((source,), actor_context=actor_context) if fact.topic == 'pets' and fact.value == 'no_pets']
    occurrences = tuple(re.finditer(re.escape(op.evidence_text), source))
    if occurrences and all(any(occurrence.start() <= fact.span[0] and fact.span[1] <= occurrence.end()
            for fact in proofs) for occurrence in occurrences):
        return
    raise PreferencePatchError('no-pet report needs its actual owned occurrence',
        path=f'patch.operations.{index}.evidence_text', reason='nonactual_requirement_evidence', field=op.field)


def validate_requirement_evidence(op, index, *, source_text=None, pending_question_fields=(), actor_context=None):
    source = source_text if source_text is not None else op.evidence_text
    validate_room_boolean_evidence(op, index, source, pending_question_fields=pending_question_fields, actor_context=actor_context)
    validate_no_pet_occurrence(op, index, source, actor_context=actor_context)
    validate_actual_numeric_evidence(op, index, source_text if source_text is not None else op.evidence_text,
        pending_question_fields=pending_question_fields, actor_context=actor_context)
    if op.op != 'set':
        return
    if op.field == F.AMENITIES:
        from api.domain.rental_amenity_requirements import (
            validate_accepted_amenity_evidence,
        )
        validate_accepted_amenity_evidence(op, index, source_text if source_text is not None else op.evidence_text)
    clauses = requirement_clauses(op.evidence_text)
    relevant = []
    if op.field == F.COMMUTE_MAX_MINUTES:
        relevant = [c for c in clauses if commute_minutes(c) == op.value]
    elif op.field == F.AMENITIES and window_requirement(op.value):
        relevant = [c for c in clauses if re.search(r"有窗|带窗|\bwindows?\b", c, re.IGNORECASE)]
        if not relevant or any(re.search(
                r"(?:不要求|不需要|不必|无需|无须|不用强求|无所谓)\s*(?:一定|必须)?\s*(?:有窗|带窗|窗户)|"
                r"(?:有窗|带窗|窗户).{0,4}无所谓|无窗也可以|"
                r"(?:no need(?: for)?|don't need|do not need)\s+(?:a\s+)?windows?|"
                r"windows?\s+(?:is\s+|are\s+)?not required|indifferent.{0,12}windows?|no windows?",
                c, re.IGNORECASE) for c in relevant):
            raise PreferencePatchError('window preference is not positively authorized',
                path=f'patch.operations.{index}.value', reason='amenity_evidence_mismatch', field=op.field)
    if op.field == F.AMENITIES and relevant:
        from api.domain.rental_amenity_requirements import (
            WINDOW,
            amenity_atom_semantic_segment,
        )
        # Full original evidence has already passed ownership and whole-value
        # grounding. Only modality is local to each named facility here.
        relevant = [amenity_atom_semantic_segment(clause, 0, len(clause), *match.span())
            for clause in relevant for match in re.finditer(WINDOW, clause, re.IGNORECASE)]
    for clause in relevant:
        strength, conflict = explicit_strength(clause, approximate=op.field == F.COMMUTE_MAX_MINUTES)
        if (op.field == F.COMMUTE_MAX_MINUTES and strength is None and not conflict
                and re.search(r"(?:分钟|minutes?|mins?)\s*(?:以内|之内|内)|不超过|最多|上限|\bwithin\b|\bat most\b|\bno more than\b", clause, re.IGNORECASE)):
            strength = PreferenceStrength.HARD
        if conflict or (strength is not None and op.strength != strength):
            raise PreferencePatchError('explicit requirement strength disagrees',
                path=f'patch.operations.{index}.strength', reason='explicit_strength_mismatch', field=op.field,
                expected_strength=strength if not conflict else None, actual_strength=op.strength)
