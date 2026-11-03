"""Current speech-act envelopes, with original spans; no business action router.

Only restrictive control consumes this projection. An owning operator is not a
third-party report merely because it shares the reporting verb's spelling.
Every other source, quotation, temporal and polarity fence remains in force.
"""
import re
from dataclasses import dataclass

_TIME_ZH = r'(?:现在|目前|此刻|今天|这轮|这次|这一轮)'
_STANCE_ZH = r'(?:明确|正式|直接)'
_OPERATOR_ZH = r'(?P<operator>要求|指示|告诉|请求)'
_CURRENT_VERBAL_ZH = re.compile(r'\s*(?:' + _TIME_ZH + r')?\s*(?:我|本人)\s*(?:' + _TIME_ZH
    + r')?\s*(?:' + _STANCE_ZH + r')?\s*' + _OPERATOR_ZH + r'\s*(?:你|您)?\s*')
_CURRENT_NOMINAL_ZH = re.compile(r'\s*(?:' + _TIME_ZH + r')?\s*我(?:(?:这轮|这次|这一轮))?的\s*'
    + r'(?P<operator>要求|指示|请求)\s*(?:现在|目前)?\s*是\s*')
_CURRENT_VERBAL_EN = re.compile(r'\s*I\s+(?:(?:am|\x27m)\s+)?(?:now\s+)?'
    r'(?P<operator>asking|requesting|telling|instructing|ask|request|tell|instruct)\s+'
    r'(?:you\s+)?(?:now\s+)?to\s*', re.IGNORECASE)
_CURRENT_NOMINAL_EN = re.compile(r'\s*my\s+(?P<operator>instruction|request)'
    r'(?:\s+(?:for\s+(?:this\s+turn|now)|now))?\s+is\s*', re.IGNORECASE)
_SPEECH_ACT = re.compile(r'要求|指示|告诉|请求|\b(?:ask(?:ing|s|ed)?|request(?:ing|s|ed)?|'
    r'tell(?:ing|s)?|told|instruct(?:ion|ing|s|ed)?)\b', re.IGNORECASE)
_NOMINAL_ACT_OBJECT = re.compile(
    r'(?:取消|撤销|撤回|删除|删掉|移除|清除|清掉|修改|更改|调整|更新|保存|记录|记下|保留)'
    r'[^，,。；;！!？?\n:：]*?(?:要求|请求|指示)(?=\s*$)')


def _speech_operators(text):
    """An act noun governed by an edit verb is not a reporting operator.

    This classifies grammatical role only: no requirement topic/value is
    extracted, and an earlier actual speech operator remains governing.
    """
    objects = tuple(match.span() for match in _NOMINAL_ACT_OBJECT.finditer(text))
    return tuple(match for match in _SPEECH_ACT.finditer(text)
        if not any(low <= match.start() and match.end() <= high for low, high in objects))


_PAST = re.compile(r'昨天|上次|之前|以前|曾经|要求过|告诉过|\b(?:yesterday|previously|earlier|asked|requested|told|instructed)\b', re.IGNORECASE)
_NEGATED_ACT = re.compile(r'不是|并非|没有|没在|不(?:是)?在|不想|不要求|\b(?:not|never|don\x27t|do not|did not|didn\x27t)\b', re.IGNORECASE)
# Only closed, source-free planning topics can introduce a neutral directive.
# An arbitrary noun phrase may instead denote somebody else's instruction.
_PLANNING_TOPIC = (r'(?:(?:(?:时间|后续|接下来|之后|今后|找房|路线)(?:的)?)?'
    r'(?:安排|计划)|找房|路线|行程|下一步)')
_DELIBERATIVE_CONTEXT = re.compile(
    r'\s*(?:(?:我|我们|他们|她们)(?:想|要|需要)?(?:先|暂时)?(?:商量|讨论|考虑)(?:一下)?'
    r'|就' + _PLANNING_TOPIC + r'而言|关于' + _PLANNING_TOPIC
    + r'|(?:that|this)(?: is|\x27s)\s+(?:only|just)\s+a\s+question)\s*', re.IGNORECASE)
_SOURCE_CONTEXT = re.compile(r'广告|原文|正文|标题|引文|房东|屋主|\b(?:ad|advertisement|source|quotation|landlord|owner)\b', re.IGNORECASE)


def _closed_information_before_request(message, sentence, separator):
    """A completed tell-information clause is not a directive carrier.

    ``我还没有告诉你具体校区，请先问我…`` contains an informational
    object BEFORE the comma and a new explicit polite request AFTER it. The
    negated tell does not own all later sibling directives. Conversely a colon
    or a missing object still introduces a complement: ``我没有告诉你：…``.
    This projects grammatical scope only, never rental fields or execution.
    """
    if separator is None or separator.group() not in {',', '，'}:
        return False
    text = sentence.group()
    head = text[:separator.start()]
    closed = re.fullmatch(r'\s*(?:我|本人)\s*(?:还|尚)?(?:没有|没|未)\s*告诉\s*(?:你|您)'
        r'(?P<object>[^，,。；;!?！？:：\n]{1,80})\s*', head)
    if closed is None or not closed['object'].strip():
        return False
    # An explicit instruction/quoted command is not an information object.
    if (_speech_operators(closed['object'])
            or re.search(r'[“”「」『』\"]|^(?:请|要|让|叫|去|不要|别)', closed['object'].strip())):
        return False
    following = re.match(r'\s*(?:请|麻烦)[^，,。；;!?！？\n]*', text[separator.end():])
    if following is None:
        return False
    from api.domain.rental_followthrough import (
        _communication_disclaimer,
        has_reported_speech,
        nonactual_request_scope,
        source_passage_open,
    )
    start = sentence.start() + separator.end() + following.start()
    end = sentence.start() + separator.end() + following.end()
    return (not nonactual_request_scope(text) and not has_reported_speech(text)
        and not source_passage_open(message, sentence.start())
        and not _communication_disclaimer(message, (start, end)))


@dataclass(frozen=True)
class DirectiveEnvelope:
    envelope_span: tuple[int, int]
    predicate_span: tuple[int, int]
    governed_span: tuple[int, int]
    actor: str
    polarity: str
    temporal: str
    attribution: str
    operator_span: tuple[int, int] | None
    predicate_detachable: bool = True

    @property
    def operative(self):
        return (self.actor, self.polarity, self.temporal, self.attribution) == (
            'current_user', 'affirmed', 'current', 'owned')


def directive_envelopes(message):
    from api.domain.rental_followthrough import (
        _CONDITIONAL_MARKER,
        _mask_quoted_scopes,
        reported_speech_matches,
        source_passage_open,
    )
    masked = _mask_quoted_scopes(message)
    for sentence in re.finditer(r'[^。；;.!！?？\n]+', masked):
        text = sentence.group()
        separator = re.search(r'[:：，]|,(?!\d{3}\b)', text)
        if _closed_information_before_request(message, sentence, separator):
            continue
        neutral = bool(separator is not None and separator.group() in {':', '：'}
            and _DELIBERATIVE_CONTEXT.fullmatch(text[:separator.start()])
            and not _speech_operators(text[:separator.start()])
            and not _SOURCE_CONTEXT.search(text[:separator.start()]))
        verbal_en = _CURRENT_VERBAL_EN.match(text)
        # Known noncurrent English speech acts still govern a to-complement.
        general_to = re.search(r'\bto\s+', text, re.IGNORECASE) if _speech_operators(text) else None
        if verbal_en is not None and (separator is None or verbal_en.end() <= separator.start()):
            head_end, body_start = verbal_en.end(), verbal_en.end()
        elif separator is not None and _speech_operators(text[:separator.start()]):
            head_end, body_start = separator.start(), separator.end()
        elif general_to is not None and _speech_operators(text[:general_to.start()]):
            head_end, body_start = general_to.end(), general_to.end()
        elif neutral:
            head_end, body_start = separator.start(), separator.end()
        else:
            continue
        head = text[:head_end]
        current = next((match for grammar in (_CURRENT_VERBAL_ZH, _CURRENT_NOMINAL_ZH,
            _CURRENT_VERBAL_EN, _CURRENT_NOMINAL_EN) if (match := grammar.fullmatch(head)) is not None), None)
        operator = ((sentence.start() + current.start('operator'), sentence.start() + current.end('operator'))
            if current is not None else None)
        reported = [match for match in reported_speech_matches(text)
            if operator is None or not (operator[0] <= sentence.start() + match.start()
                and sentence.start() + match.end() <= operator[1])]
        conditional = bool(_CONDITIONAL_MARKER.search(head)
            or re.search(r'比如|例如|示例|举例|\b(?:example|hypothetical)\b', head, re.IGNORECASE))
        # Comma/colon introduces the complement; its first clause is the
        # candidate predicate, while the owning carrier governs its siblings.
        body_end = next((match.start() for match in re.finditer(r'，|,(?!\d{3}\b)', text)
            if match.start() >= body_start), len(text))
        start = body_start + len(text[body_start:body_end]) - len(text[body_start:body_end].lstrip())
        end = body_end - len(text[body_start:body_end]) + len(text[body_start:body_end].rstrip())
        if start >= end:
            continue
        envelope_start = sentence.start() + len(text) - len(text.lstrip())
        yield DirectiveEnvelope(envelope_span=(envelope_start, sentence.start() + end),
            predicate_span=(sentence.start() + start, sentence.start() + end),
            governed_span=(sentence.start(), sentence.end()),
            actor='current_user' if current is not None or neutral else 'other_or_unknown',
            polarity='negated' if _NEGATED_ACT.search(head) else 'affirmed',
            temporal='past' if _PAST.search(head) else 'current',
            attribution='nonactual' if reported or conditional or source_passage_open(message, sentence.start()) else 'owned', operator_span=operator,
            predicate_detachable=not neutral)
