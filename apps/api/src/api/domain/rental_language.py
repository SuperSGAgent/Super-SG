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


# Structural current/focus operators, not an actor or residence assertion.
# The full original clause must still prove source, modality and ownership.
CURRENT_SPEAKER_FOCUS = r"(?:(?:实际(?:上)?|确实|的确|现在|目前|当前)\s*)*(?:(?:就|正)是\s*)?"


def inclusive_plural_speaker_subject(text: str) -> bool:
    """Inclusive self + kinship apposition, not an inferred actor or count.

    A possessive relation such as our parents/friend/company is not this
    construction. The ordinary full-report writer still proves the literal
    people predicate, quantity, provenance and currentness independently.
    """
    apposition = r'(?:夫妻|情侣|两口子|(?:父|母)(?:子|女)|兄弟|姐妹|兄妹|姐弟)'
    return bool(re.fullmatch(CURRENT_SPEAKER_FOCUS + r'我们(?:' + apposition + r')?', text.strip()))


def singular_speaker_subject(text: str) -> bool:
    """A singular self subject, not standalone proof of an occupant count.

    Used to distinguish a repeated self-residence predicate from an additional
    person. The actual writer still proves cardinality, role and full scope.
    """
    return bool(re.fullmatch(r'(?:(?:只|仅)(?:有)?|就|只是|还是)?'
        r'(?:我(?:自己|本人)?|本人|自己)(?:一(?:个)?人|独自|单独)?'
        r'(?:(?:也|还|会|要|就|仍然|仍|继续|将)\s*)*', text.strip()))


def sole_room_use(quote: str) -> bool:
    """Exclusive person object, retaining denials and coordinated residents."""
    chinese = re.search(r'(?P<subject>(?:我|本人)?自己)(?:住|入住)一(?:间|个)(?:普通房|主人房|卧室|房间|房)', quote)
    if chinese is not None:
        boundary = max((quote.rfind(mark, 0, chinese.start()) for mark in '。；;，,\n'), default=-1) + 1
        prefix = quote[boundary:chinese.start()]
        # Other residents are not automatically this room's occupants. The
        # writer checks the full actual report's same-bedroom relation/count;
        # a landlord or roommate in another bedroom does not refute this.
        return singular_speaker_subject(chinese['subject']) and not re.search(
            r'不是|并非|不|没|假设|如果|假如|他说|她说|朋友|同事|他|她', prefix)
    sole_use = re.search(r"\b(?:room|bedroom|home|apartment|flat|accommodation)"
        r"\s+for\s+(?:just|only)\s+me\b", quote, re.IGNORECASE)
    if sole_use is None or re.search(r"\b(?:not|isn't|isnt|don't|do not|didn't|never)\b",
            quote[:sole_use.end()], re.IGNORECASE):
        return False
    tail = quote[sole_use.end():]
    residence = r'(?:move|moving|live|living|stay|staying|reside|residing|occupy|occupying)'
    self_denial = (r'\bI\s+(?:(?:will|shall|would|do|am)\s+not|never|won\x27t|don\x27t)\s+'
        r'(?:be\s+)?' + residence + r'\b|'
        r'\bI\s+(?:am\s+)?(?:only\s+|just\s+)?helping\s+(?:and|but)\s+'
        r'(?:(?:will|shall|would|do)\s+)?not\s+(?:be\s+)?' + residence + r'\b')
    if re.search(self_denial, tail, re.IGNORECASE):
        return False
    if re.match(r"[\s,，;；—–-]*(?:and|with|plus|as well as)\b", tail, re.IGNORECASE):
        return False
    human = r'(?:partner|spouse|wife|husband|girlfriend|boyfriend|mother|father|parent|brother|sister|child|son|daughter|roommate|flatmate|friend)'
    return not re.search(r'\b(?:(?:my|our|a|the)\s+)?' + human
            + r'\s+(?:(?:will|shall|also|is|are|be)\s+)*'
            r'(?:live|living|move|moving|stay|staying|reside|residing|occupy|occupying)\b', tail, re.IGNORECASE)


def neutral_resident_count(quote: str) -> int | None:
    """Literal count as the residence subject, without a person/actor claim.

    This dimensional proof supplies no role, provenance or currentness. The
    writer must connect it to an actual current role in the original report.
    """
    match = re.fullmatch(
        rf"(?:(?:现在|目前|实际|实际上|总共|一共|共)\s*)*"
        rf"(?P<zh>{NUMBER})\s*(?:个|位|名)?人\s*"
        r"(?:将|会|要)?(?:一起|共同)?(?:入住|搬入|搬进去|居住|住)"
        r"(?:这里|这(?:间|套)房(?:子)?)?|"
        rf"(?P<en>{NUMBER})\s+(?:people|persons?|occupants?|residents?)\s+"
        r"(?:will\s+)?(?:move\s+in|live|stay|reside)(?:\s+here)?",
        quote.strip().rstrip('。.!！').strip(), re.IGNORECASE,
    )
    number = literal_number(match['zh'] or match['en']) if match else None
    return int(number) if number is not None and number.is_integer() and 1 <= number <= 20 else None


def household_counts(quote: str) -> set[int]:
    """Actual people-count evidence; pronouns, pets and bedroom counts are not it."""
    matches = re.finditer(
        rf"一家(?P<family>{NUMBER})口|family\s+of\s+(?P<en>{NUMBER})\b|"
        rf"(?<![A-Za-z0-9])(?P<count>{NUMBER})\s*(?:(?:个人|人(?!民))(?!\s*价)|persons?\b|people\b|occupants\b)",
        quote, re.IGNORECASE,
    )
    counts = {int(n) for m in matches
              if (n := literal_number(next(v for v in m.groupdict().values() if v)))
              is not None and n.is_integer() and 1 <= n <= 20}
    if re.search(r"情侣|夫妻|两口子|我们俩|\b(?:couple|two of us)\b", quote, re.IGNORECASE) and not re.search(r"孩子|儿童|父母|室友|\b(?:children|child|kids?|parents?|roommates?)\b", quote, re.IGNORECASE):
        counts.add(2)
    if re.search(r"我独自|我自己住|\b(?:live alone|just myself)\b", quote, re.IGNORECASE):
        counts.add(1)
    # Exclusive singular residence is cardinality evidence, unlike a bare
    # pronoun or exclusive ownership of a room. Consume the full predicate;
    # conjunctions, other residents and denials cannot be clipped away here.
    if re.fullmatch(r'\s*(?:(?:目前|现在|实际)\s*)*(?:只有|仅有|仅|只|就)'
            r'(?:我(?:自己|本人)?|本人)(?:一(?:个)?人)?(?:入住|居住|住|搬入|搬进)'
            r'(?:这里|这间房)?\s*[。.!！]?\s*', quote):
        counts.add(1)
    # An exclusive person object of residence/room use is explicit count,
    # unlike "my room" or a room-size adjective. Full source/actor/modality
    # checks remain at the strict writer; this never creates a proposal.
    if sole_room_use(quote):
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
