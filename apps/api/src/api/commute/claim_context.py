"""Shared contextual travel assertions; time units alone are not travel."""
import re

_TRAVEL_CONTEXT = re.compile(
    r"全程|出行|行程|通勤|车程|路程|地铁|公交|巴士|步行|骑行|开车|驾车|路线|(?:到|至).{1,30}(?:需|约)|\b(?:commut\w*|transit|journey|trip|walk\w*|driv\w*|away)\b",
    re.IGNORECASE,
)


def travel_assertion_context(text: str) -> bool:
    return bool(_TRAVEL_CONTEXT.search(text))
