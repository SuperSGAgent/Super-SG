"""Small literal recognizers, shared by fallback and proposal validation.

They supplement semantic extraction, never infer routes or listing facts.
Callers retain the original clause as evidence and handle negation/alternatives.
"""

import re
import unicodedata

NUMBER = r"(?:[0-9０-９]+(?:[.．][0-9０-９]+)?|[零〇一二两三四五六七八九十百]+|one|two|three|four|five|six|seven|eight|nine|ten|twelve|thirty|forty|sixty)"
RANGE_OR_MINIMUM = re.compile(
    rf"{NUMBER}\s*(?:到|至|[-~～–]|\bor\b)\s*{NUMBER}|至少|最低|以上|\b(?:at least|minimum|between|over|more than)\b",
    re.IGNORECASE,
)
DURATION = re.compile(
    rf"(?<![\w.])(?P<english_half>half\s+(?:an?\s+)?hour)\b|"
    rf"(?P<half>半小时)|(?<![A-Za-z0-9０-９.．])(?P<number>{NUMBER})\s*[-－]?\s*"
    r"(?P<unit>分钟|小时|minutes?\b|mins?\b|hours?\b|hrs?\b)(?P<extra_half>半)?",
    re.IGNORECASE,
)
LEASE_DURATION = re.compile(
    rf"半年|(?<![A-Za-z0-9０-９.．]){NUMBER}\s*[-－]?\s*(?:个月|月|年|months?\b|years?\b)",
    re.IGNORECASE,
)
SHARED_ROOM = re.compile(
    r"合租|单间|租房间|(?:租|找)\s*(?:一|1)?\s*(?:个房间|间房)|(?:租|找)[一1]间[^，,。；;!?！？]{0,24}房间|"
    r"独立(?:卧室|房间)|private bedroom|private room|普通房|主人房|\bshared\b|\broom\s+rent\b|"
    r"\b(?:rent(?:ing)?|looking for)\s+(?:a|one|1|single|a single)\s+room\b|"
    r"\b(?:single|common|master)\s+room\b",
    re.IGNORECASE,
)
AMBIGUOUS_DURATION = re.compile(
    r"不要|不想|不是|不一定|不确定|取消|或者|还是|或|\b(?:not|don't|maybe|or|cancel)\b",
    re.IGNORECASE,
)


def literal_number(text: str) -> float | None:
    text = unicodedata.normalize("NFKC", text).lower()
    words = dict(
        zip(
            (
                "one",
                "two",
                "three",
                "four",
                "five",
                "six",
                "seven",
                "eight",
                "nine",
                "ten",
                "twelve",
                "thirty",
                "forty",
                "sixty",
            ),
            (*range(1, 11), 12, 30, 40, 60),
        )
    )
    if text in words:
        return float(words[text])
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text) if len(text) <= 8 else None
    digits = {char: n for n, char in enumerate("零一二三四五六七八九")}
    digits.update({"两": 2, "〇": 0})
    if text in digits:
        return float(digits[text])
    if text.count("十") == 1 and len(text) <= 3:
        tens, ones = text.split("十")
        if (not tens or tens in digits) and (not ones or ones in digits):
            return float(digits.get(tens, 1) * 10 + digits.get(ones, 0))
    return None


def household_counts(quote: str) -> set[int]:
    """Actual people-count evidence; pronouns, pets and bedroom counts are not it."""
    matches = re.finditer(
        rf"一家(?P<family>{NUMBER})口|family\s+of\s+(?P<en>{NUMBER})\b|"
        rf"(?<![A-Za-z0-9])(?P<count>{NUMBER})\s*(?:个人|人(?!民)|persons?\b|people\b|occupants\b)",
        quote, re.IGNORECASE,
    )
    counts = {int(n) for m in matches
              if (n := literal_number(next(v for v in m.groupdict().values() if v)))
              is not None and n.is_integer() and 1 <= n <= 20}
    if re.search(r"情侣|夫妻|两口子|我们俩|\b(?:couple|two of us)\b", quote, re.IGNORECASE) and not re.search(r"孩子|儿童|父母|室友|\b(?:children|child|kids?|parents?|roommates?)\b", quote, re.IGNORECASE):
        counts.add(2)
    if re.search(r"我独自|我自己住|\b(?:live alone|just myself)\b", quote, re.IGNORECASE):
        counts.add(1)
    return counts


def commute_minutes(clause: str) -> float | None:
    if RANGE_OR_MINIMUM.search(clause):
        return None
    matches = list(DURATION.finditer(clause))
    if not matches or len(matches) > 2:
        return None
    totals = []
    units = []
    for match in matches:
        if match.group("half") or match.group("english_half"):
            totals.append(30.0)
            units.append("hour")
        else:
            number = literal_number(match.group("number"))
            if number is None:
                return None
            hours = bool(re.match(r"小时|h", match.group("unit"), re.IGNORECASE))
            if match.group("extra_half") and not hours:
                return None
            totals.append(
                number * (60 if hours else 1) + (30 if match.group("extra_half") else 0)
            )
            units.append("hour" if hours else "minute")
    if len(matches) == 2 and (
        units != ["hour", "minute"]
        or clause[matches[0].end() : matches[1].start()].strip()
        not in ("", "and", "又")
    ):
        return None
    total = sum(totals)
    return total if 1 <= total <= 240 else None


def lease_literal(clause: str) -> str | None:
    matches = list(LEASE_DURATION.finditer(clause))
    if len(matches) != 1 or RANGE_OR_MINIMUM.search(clause):
        return None
    literal = matches[0].group()
    number = re.match(NUMBER, literal, re.IGNORECASE)
    if number and (literal_number(number.group()) or 0) <= 0:
        return None
    return literal
