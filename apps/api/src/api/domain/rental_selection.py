"""Current affirmative presentation cardinality, with literal user provenance.

An internal output bound, not a search limit or permission to replace candidates.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class RequestedSelectionCount:
    count: int
    quote: str
    start: int
    end: int


def affirmative_request_clauses(message: str):
    """Yield owned imperative scopes without shedding quoted/conditional context."""
    yield from current_user_request_scopes(message, allow_questions=False)


def current_user_request_scopes(message: str, *, allow_questions: bool):
    """Origin safety only: never identify an action, field, value or goal.

    Semantic purpose stays model-proposed. Control/cardinality retain their
    stricter imperative policy; task requests can be genuine questions.
    Original offsets survive quotation masking.
    """
    if allow_questions:
        from api.domain.rental_followthrough import owned_task_request_scopes
        yield from owned_task_request_scopes(message)
        return
    masked = re.sub(r'''“[^”]*”|「[^」]*」|『[^』]*』|《[^》]*》|‘[^’]*’|"[^"\n]*"|(?<!\w)'[^'\n]*'(?!\w)''',
                    lambda match: ' ' * len(match.group()), message)
    for sentence in re.finditer(r'[^。；;.!！?？\n]+[?？]?', masked):
        scope = sentence.group()
        if re.search(r'假设|假如|如果|要是|比如|例如|是否|为什么|什么意思|有人说|他说|她说|(?:广告|原文|房东|屋主|中介|朋友|对方|别人|他们|她们)(?:里|中)?(?:说|写|表示|要求)|\b(?:if|suppose|hypothetically|example|whether|should|said|someone|means?|meaning)\b', scope, re.IGNORECASE):
            continue
        for clause in re.finditer(r'[^，,]+', scope):
            from api.domain.rental_followthrough import source_passage_open
            if source_passage_open(message, sentence.start() + clause.start()):
                continue
            # A following factual question does not revoke an earlier explicit
            # command ("暂停，核对已展示广告：哪些费用另计？"). The queried
            # clause itself still grants no execution/control authority.
            if not allow_questions and re.search(r'[?？]', clause.group()):
                continue
            start = sentence.start() + clause.start()
            yield clause.group(), start


def current_user_request_occurrence(message, quote, span, *, personal_execution=True):
    """An exact occurrence, not the same words borrowed from another scope."""
    if (span is None or not 0 <= span[0] < span[1] <= len(message)
            or message[slice(*span)] != quote or not quote.strip()):
        return False
    if personal_execution:
        from api.domain.rental_followthrough import (
            denied_task_execution_occurrence,
            rental_search_control,
        )
        if rental_search_control(message) == 'pause' or denied_task_execution_occurrence(message, span):
            return False
    scopes = tuple(current_user_request_scopes(message, allow_questions=True))
    substantive = [position for position in range(*span)
        if not message[position].isspace() and message[position] not in '，,。；;.!！?？']
    return bool(substantive) and all(any(start <= position < start + len(clause)
        and clause[position - start] == message[position] for clause, start in scopes)
        for position in substantive)


def requested_selection_count(message: str) -> RequestedSelectionCount | None:
    counts = []
    number = r'(?P<number>[1-9]\d*|one|two|three|一|两|二|三)'
    action = r'(?:(?:请|先|只|再|帮我|给我|为我|现在|麻烦)\s*)*(?:比较|对比|列出|展示|推荐|挑选|给我|compare|list|show|recommend|select)\s*(?:(?:刚才(?:的)?|之前(?:的)?|已展示(?:的)?|the|me|only|just|exactly|first|previous|shown|last|up to|at most|最多|至多)\s*)*'
    pattern = re.compile(action + number + r'\s*(?:套|条|个(?:选择|选项|房源|房间|广告)?|间|(?:\s+(?:options?|homes?|listings?|rooms?|ads?))?\b)', re.IGNORECASE)
    for clause, start in affirmative_request_clauses(message):
        if re.search(r'(?:不要|不用|别|不需要|不想|不)(?:再)?\s*(?:比较|对比|列出|展示|推荐|挑选|给我)|\b(?:do not|don\x27t|not|never)\s+(?:compare|list|show|recommend|select)\b', clause, re.IGNORECASE):
            continue
        for match in pattern.finditer(clause):
            if re.match(r'\s*(?:或(?:者)?|到|至|or\b|to\b|[-–])\s*(?:[1-9]\d*|one|two|three|一|两|二|三)', clause[match.end():], re.IGNORECASE):
                continue
            raw = match.group('number').lower()
            count = {'one': 1, 'two': 2, 'three': 3, '一': 1, '两': 2, '二': 2, '三': 3}.get(raw)
            if count is None:
                count = int(raw)
            counts.append(RequestedSelectionCount(count, match.group(), start + match.start(), start + match.end()))
    return counts[0] if counts and len({item.count for item in counts}) == 1 else None


def selection_limit(message: str) -> int:
    request = requested_selection_count(message)
    return min(3, request.count) if request else 3


def bounded_selection_ids(message, listing_ids):
    # Bound before family/eligibility filtering: a failed requested member does
    # not authorize substituting another candidate from the comparison pool.
    return tuple(dict.fromkeys(listing_ids))[:selection_limit(message)]
