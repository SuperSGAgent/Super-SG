"""Request-local response language, never preference or source evidence.

Only owned user messages in the current task epoch may establish continuity.
Assistant prose, advertisements and model observations are not language authority.
"""
import re
from collections.abc import Iterable

_QUOTES = re.compile(r"""[\"“「『`][^\"”」』`\n]*[\"”」』`]|(?<![A-Za-z])'[^'\n]*'""")
_NONACTUAL = re.compile(
    r"假设|假如|如果|要是|例如|比如|广告|原文|引用|不要|不用|不想|无需|不是|不能|别|"
    r"\b(?:if|suppose|hypothetically|example|quote|advertisement|said|says|not|never|don't|do not)\b",
    re.IGNORECASE,
)
_REPORTED_OR_CONDITIONAL = re.compile(
    r"假设|假如|如果|要是|例如|比如|广告|原文|引用|"
    r"\b(?:if|suppose|hypothetically|example|quote|advertisement|source|listing|landlord|said|says)\b", re.IGNORECASE,
)
_SWITCH = re.compile(
    r"(?:(?:请|可以|可|继续)?\s*(?:用|使用)|改成|换成|改用|换用|切换到|说)\s*(?P<zh>中文|汉语|英文|英语)"
    r"(?:回答|回复|交流|沟通)?|"
    r"(?:reply|respond|answer|continue|speak|switch|use)\s+(?:to\s+|in\s+)?(?P<en>english|chinese|mandarin)\b",
    re.IGNORECASE,
)


def response_language(user_messages: Iterable[str]) -> str:
    """Reduce committed epoch user turns plus current input; no global memory.

    A number, acknowledgement or entity cannot override an established language.
    Once established, only an actual language request switches it. This prevents
    pasted bilingual advertisements from changing the conversation implicitly.
    """
    language = None
    for message in user_messages:
        text = _QUOTES.sub('', message)
        requested = []
        for clause in (() if _REPORTED_OR_CONDITIONAL.search(text) else re.split(r'[，,。；;!?！？\n]', text)):
            if _NONACTUAL.search(clause):
                continue
            for match in _SWITCH.finditer(clause):
                target = (match.group('zh') or match.group('en')).lower()
                requested.append('Chinese' if target in {'中文', '汉语', 'chinese', 'mandarin'} else 'English')
        if requested and len(set(requested)) == 1:
            language = requested[0]
        elif language is None:
            if re.search(r'[\u3400-\u9fff]', text):
                language = 'Chinese'
            elif re.search(r'\b(?:i|we|my|our|please|looking|need|want|budget|rent|find)\b', text, re.IGNORECASE):
                language = 'English'
    return language or 'English'


def tools_response_language(tools) -> str:
    """Use the same request-local authority in every author/rendering sink."""
    reports = tuple(getattr(tools, 'language_reports', getattr(tools, 'user_reports', ())))
    messages = (tools.message,) if getattr(tools, 'context_reset', False) else (
        reports if reports and reports[-1] == tools.message else (*reports, tools.message))
    cached = getattr(tools, 'reset_response_language' if getattr(tools, 'context_reset', False) else 'response_language', None)
    return cached if cached in {'Chinese', 'English'} else response_language(messages)


def chinese_response(tools) -> bool:
    return tools_response_language(tools) == 'Chinese'
