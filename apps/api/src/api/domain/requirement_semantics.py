"""Shared role/polarity evidence; not a place resolver or property fact source."""

import re
from dataclasses import dataclass

_SENTENCE_BOUNDARY = re.compile(r'[。；;！!?？\n]|\.(?=\s|$)')


def assertion_sentence_scopes(text: str):
    """Complete original sentence spans; question stance and decimals survive."""
    cursor = 0
    for boundary in _SENTENCE_BOUNDARY.finditer(text):
        end = boundary.end() if boundary.group() in {'?', '？'} else boundary.start()
        if text[cursor:end].strip():
            yield cursor, end
        cursor = boundary.end()
    if text[cursor:].strip():
        yield cursor, len(text)


@dataclass(frozen=True)
class AssertionModality:
    """Polarity of obligation words in one already attributed source clause.

    This validates proposed strength, never extracts a preference or changes
    its value. A negated obligation differs from an obligatory negation.
    """
    hard_spans: tuple[tuple[int, int], ...]
    soft_spans: tuple[tuple[int, int], ...]
    negated_obligation_spans: tuple[tuple[int, int], ...]


def assertion_modality(clause: str, *, approximate=False) -> AssertionModality:
    relaxed = tuple(match.span() for match in re.finditer(
        r"(?:并不是|不是|并非|非|不再是|不一定是|不)\s*(?:必须|必需|只能|硬性要求)|"
        r"不必|无需|无须|不用强求|不强求|可有可无|"
        r"(?:不是|并非)(?:完全|一定|一概)?不(?:看|考虑|接受)|"
        r"\b(?:not|isn't|aren't)(?:\s+necessarily)?(?:\s+a)?\s+(?:must|required|mandatory|essential|necessary|requirement)\b|"
        r"\bno longer\s+(?:required|mandatory|essential|necessary)\b|"
        r"\bnon[ -]?mandatory\b|\boptional\b", clause, re.IGNORECASE))
    non_requirement = tuple(match.span() for match in re.finditer(r"\bnot only\b", clause, re.IGNORECASE))
    negated_soft = tuple(match.span() for match in re.finditer(
        r"(?:不是|并非|不)(?:最好|优先|希望|倾向)|"
        r"\b(?:not|don't|do not)\s+(?:prefer|hope|wish)\b", clause, re.IGNORECASE))
    def uncovered(match, ranges):
        return not any(start <= match.start() and match.end() <= end for start, end in ranges)
    hard = tuple(match.span() for match in re.finditer(r"必须|只能|\b(?:must|only|required|mandatory|essential|necessary)\b", clause, re.IGNORECASE)
                 if uncovered(match, (*relaxed, *non_requirement)))
    soft = tuple(match.span() for match in re.finditer(
        r"最好|优先|尽量|希望|倾向|尽可能|更好|更喜欢|(?:当然)?方便|加分|nice.to.have|\bbonus\b|"
        r"\b(?:prefer|preferably|ideally|hope)\b|would like", clause, re.IGNORECASE)
        if uncovered(match, negated_soft))
    if approximate and not hard:
        soft += tuple(match.span() for match in re.finditer(
            r"左右|大约|大概|约|\b(?:around|about|approximately)\b", clause, re.IGNORECASE))
    return AssertionModality(hard, soft, relaxed)


def requirement_clauses(text: str) -> list[str]:
    """Sentence/coordinate boundaries, preserving decimal numbers and quotes."""
    # A standalone acceptance tail belongs to the preceding alternatives, not
    # to an unrelated later field. Keep its original punctuation as evidence.
    tail = r"(?!\s*(?:都可以|都行|均可|无所谓|either (?:is |would be )?(?:fine|okay|ok|works?)))"
    boundaries = r"[。；;!?！？\n]|，" + tail + r"|(?<!\d)," + tail + r"|,(?!\d{3}(?:\D|$))" + tail + r"|\.(?=\s|$)"
    return [part.strip() for part in re.split(boundaries, text, flags=re.IGNORECASE) if part.strip()]


def assertion_sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Shared strong sentence scope, excluding decimal punctuation boundaries."""
    boundaries = tuple(_SENTENCE_BOUNDARY.finditer(text))
    left = max((m.end() for m in boundaries if m.end() <= start), default=0)
    right = min((m.end() if m.group() in {'?', '？'} else m.start()
        for m in boundaries if m.start() >= end), default=len(text))
    return left, right


def entity_pattern(value: str) -> str:
    # Hyphens belong to names. 'north' inside 'one-north' is not a region mention.
    return r"(?<![A-Za-z0-9_\-])" + re.escape(value) + r"(?![A-Za-z0-9_\-])"


def flexible_residence(clause: str) -> bool:
    return bool(
        re.search(r"区域|地区|(?<!工作)(?<!公司)(?<!通勤)地点|住哪|哪里|\barea\b|(?<!work )\blocation\b|anywhere", clause, re.IGNORECASE)
        and re.search(r"不限|不限定|不局限|不一定(?:非)?在|都可以|都行|灵活|flexible|anywhere|not restricted|not limited", clause, re.IGNORECASE)
    )


def non_residential_reference(message: str, value: str) -> bool:
    # Generic facilities describe a home's surroundings, not a named home area.
    if re.fullmatch(r"\s*(?:附近|有|靠近|近|在|想住|希望|周边|周围|的|near|a|an|the|around|\s)*(?:超市|商场|公园|医院|supermarket|mall|park|hospital)(?:附近|周边|周围|就好|即可|就行|会加分|nearby|\s)*[。.!！]?", value, re.IGNORECASE):
        return True
    if affirmed_residential_reference(message, value):
        return False
    occurrences = list(re.finditer(entity_pattern(value), message, re.IGNORECASE))
    if not occurrences:
        # Only reject an actual partial name; do not decide novel paraphrases.
        return value.casefold() in message.casefold()
    relevant = [c for c in requirement_clauses(message)
                if re.search(entity_pattern(value), c, re.IGNORECASE)]
    residential = r"想住|住在|租在|想在.{0,40}(?:租|住|找房)|居住区域|(?:live|living|stay|rent)\s+(?:in|near|around)|\b(?:area|neighbou?rhood)\b"
    if any(re.search(residential, c, re.IGNORECASE) and not flexible_residence(c)
           and not re.search(r"不想住|不住|不要住|don't want to live|do not live", c, re.IGNORECASE)
           for c in relevant):
        return False
    return bool(relevant) and all(
        flexible_residence(c) or re.search(r"上班|工作|公司|学校|通勤|目的地|常去|office|work|school|commut|destination", c, re.IGNORECASE)
        for c in relevant
    )


def workplace_literal(clause: str) -> str | None:
    if re.search(r"不在|不去|不再|可能|也许|是否|[?？]|don't work|not work|maybe", clause, re.IGNORECASE):
        return None
    match = re.search(r"(?:在|去)\s*(.{1,64}?)\s*(?:上班|工作)", clause)
    if match:
        return match.group(1).strip()
    moved = re.search(r"\b(?:office|workplace) (?:has )?moved to\s+([A-Za-z0-9][A-Za-z0-9 _-]{0,63})(?:[.;,]|$)", clause, re.IGNORECASE)
    if moved:
        return moved.group(1).strip()
    named = re.fullmatch(r"\s*(?:我的|我们)?(?:工作|公司|办公室)(?:地点)?(?:在|是|改到|搬到)\s*(.{1,64})", clause)
    if named:
        return named.group(1).strip()
    match = re.search(r"\bwork(?:ing)?\s+(?:at|in)\s+([A-Za-z0-9][A-Za-z0-9 _\-]{0,63}?)(?:\s+(?:four|three|two|\d+)\s+days|\s+(?:but|although|while|and\s+(?:prefer|hope|need|want|would))\b|[.;,]|$)", clause, re.IGNORECASE)
    return match.group(1).strip() if match else None


def frequency_literal(clause: str) -> str | None:
    number = r"[一二两三四五六七1-7]"
    match = re.search(rf"(?:每周|一周).{{0,70}}?{number}\s*(?:天|次)|\b(?:[1-7]|one|two|three|four|five|six|seven)\s+days?\s+(?:a|per|each)\s+week\b|每天|每日|\bdaily\b|\bweekly\b", clause, re.IGNORECASE)
    return match.group() if match else None


def frequent_travel_intent(text: str) -> bool:
    """Affirmed visits, not an amenity wish or a negated daily-visit example."""
    pattern = r"经常去|常去|一般去|通常去|每天去|每周.{0,8}去|frequently visit|often go to|usual destination"
    for clause in requirement_clauses(text):
        for match in re.finditer(pattern, clause, re.IGNORECASE):
            prefix = clause[max(0, match.start() - 12):match.start()]
            if not re.search(r"不是|并非|不|没有|不要|并不|not|don't|never", prefix, re.IGNORECASE):
                return True
    return False


def approximate_date(clause: str) -> bool:
    return bool(re.search(r"上旬|中旬|下旬|月底|月初|月中|mid[- ](?:nov|dec|jan|feb|mar|apr|may|jun|jul|aug|sep|oct)|early next month|late next month", clause, re.IGNORECASE))


PUBLIC_MODES = r"(?:地铁|巴士|公交|MRT|bus|train)"


def normalize_public_alternatives(clause: str) -> str:
    """Bus OR train is one allowed mode family, not two journey durations."""
    return re.sub(PUBLIC_MODES + r"\s*(?:或(?:者)?|还是|or)\s*" + PUBLIC_MODES,
                  "公共交通", clause, flags=re.IGNORECASE)


def station_reference_not_requirement(clause: str) -> bool:
    """A lower-priority comparator or a trip mode does not assert proximity."""
    return bool(re.search(
        r"(?:不要|别|不必).{0,20}(?:限定|限制|推断|假设|默认).{0,15}(?:地铁|MRT|station)|"
        r"比.{0,20}(?:地铁|MRT|station).{0,8}(?:重要|优先)|比起.{0,20}(?:地铁|MRT|station)|"
        r"(?:地铁|MRT|station).{0,12}(?:不重要|不用强求|不需要|不要求)|"
        r"(?:不需要|不要求|不必).{0,12}(?:靠近|近).{0,8}(?:地铁|MRT)|"
        r"(?:more important than|matters more than|rather than).{0,30}(?:MRT|station|train)|"
        r"(?:地铁|巴士|bus|train|MRT).{0,12}(?:到|去).{0,20}(?:分钟|minutes?)",
        clause, re.IGNORECASE))


def tenant_has_no_pets(clause: str) -> bool:
    return bool(re.search(r"(?:我|我们)?(?:没有|没养|不养)宠物|(?:we|I) (?:have no|don't have|do not have) pets?", clause, re.IGNORECASE))


def singapore_today():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Asia/Singapore")).date()


def relative_calendar_month(clause: str, *, today=None) -> dict[str, str] | None:
    """Only whole, explicitly relative months; never invent early/mid/late days."""
    import calendar
    from datetime import date
    if approximate_date(clause) or re.search(r"\b(?:early|mid|late)(?:\s+next)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\b", clause, re.IGNORECASE):
        return None
    # A specific day or alternatives are not a whole-month request.
    if re.search(r"月\s*(?:[0-9]{1,2}|[一二三四五六七八九十]+)\s*(?:日|号)|next month.{0,8}\d", clause, re.IGNORECASE) or len(re.findall(r"(?:1[0-2]|[1-9])月", clause)) > 1:
        return None
    today = today or singapore_today()
    match = re.search(r"(明年|今年|后年)\s*(1[0-2]|[1-9])月", clause)
    if match:
        year = today.year + {"今年": 0, "明年": 1, "后年": 2}[match[1]]
        month = int(match[2])
    elif re.search(r"下个月|next month", clause, re.IGNORECASE):
        year, month = today.year + (today.month == 12), today.month % 12 + 1
    else:
        names = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
        found = re.search(r"\bnext\s+(" + "|".join(names) + r")\b", clause, re.IGNORECASE)
        if not found or len(re.findall("|".join(names), clause, re.IGNORECASE)) != 1 or re.match(r"\s*\d", clause[found.end():]):
            return None
        month = next(i for i, name in enumerate(names, 1) if name.casefold() == found[1].casefold())
        year = today.year + (month <= today.month)
    return {"earliest": date(year, month, 1).isoformat(),
            "latest": date(year, month, calendar.monthrange(year, month)[1]).isoformat()}


def normalized_frequency(value: str) -> str | None:
    """Canonical meaning is distinct from the exact source quote (legacy safe)."""
    from api.domain.rental_language import literal_number
    text = value.strip().lower()
    if text in {"daily", "每天", "每日", "1/day"}:
        return "1/day"
    if text in {"weekly", "每周", "1/week"}:
        return "1/week"
    match = re.search(r"([1-7])/week", text)
    if match and match.group() == text:
        return text
    literal = frequency_literal(text)
    if not literal:
        return None
    if re.search(r"每周|一周|week", literal):
        match = re.search(r"([一二两三四五六七1-7]|one|two|three|four|five|six|seven)\s*(?:天|次|days?)", literal)
        count = literal_number(match.group(1)) if match else None
        if count is not None and 1 <= count <= 7:
            return f"{int(count)}/week"
    return None


def household_pet_literal(text: str) -> str | None:
    """Only affirmed possession/bringing; never a question about a listing."""
    from api.domain.rental_user_choices import project_user_choices
    choices = {f.value for f in project_user_choices((text,)) if f.topic == "pets"}
    if choices == {"no_pets"}:
        return "none"
    if tenant_has_no_pets(text):
        return "none"
    if re.search(r"不带|不养|没养|没有猫|没有狗|not bringing|no cats|no dogs|还没决定|不确定|not sure", text, re.IGNORECASE):
        return None
    if re.search(r"要能|想养|希望养|打算养|would like to|want to|plan to", text, re.IGNORECASE):
        return None
    if re.search(r"[?？]|是否|能否|允许|可不可以|\b(?:does|can|allowed|allow)\b", text, re.IGNORECASE):
        return None
    if not re.search(r"带|养|我们.{0,12}有|我.{0,8}有|\b(?:have|bringing|bring|with|own)\b", text, re.IGNORECASE):
        return None
    species = [kind for pattern,kind in ((r"猫|\bcats?\b", "cat"), (r"狗|\bdogs?\b", "dog")) if re.search(pattern,text,re.IGNORECASE)]
    return ",".join(species) if species else None


def bedroom_minimum_literal(text: str) -> int | None:
    from api.domain.rental_language import literal_number
    matches = list(re.finditer(r"([一二两三四五六七八九十0-9]{1,2}|one|two|three|four|five)\s*(?:间卧室|卧室|居室|房(?!式)|[- ]?bedrooms?\b)", text, re.IGNORECASE))
    counts = {int(n) for m in matches if (n := literal_number(m.group(1))) is not None}
    if len(counts) == 1:
        return next(iter(counts))
    # Explicit concession describes a newly acceptable lower floor, not two
    # incompatible simultaneous exact counts. Unqualified '2 or 3' stays unknown.
    if counts and re.search(r"退一步|也行|也可以|可以接受|可接受|would also work|also (?:fine|okay|ok)|can (?:accept|settle)|instead",text,re.IGNORECASE):
        return min(counts)
    return None


def budget_target_literal(text: str):
    for clause in requirement_clauses(text):
        match = re.search(r"(?:最好|理想|目标|ideal(?:ly)?|prefer(?:ably)?|target)[^0-9，,。.;；\n]{0,32}([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{3,6})(?![0-9])", clause, re.IGNORECASE)
        if match and re.search(r"月租|租金|预算|rent|budget|S\$|SGD|\$", clause, re.IGNORECASE):
            return float(match.group(1).replace(",", "")), match.group()
    return None


def is_property_query(clause: str, message: str = "") -> bool:
    """Question cues belong to their clause, not an unrelated sentence's 'do'."""
    return bool(re.search(r"吗|么|是否|能否|能不能|可不可以|会不会|哪些|多少|担心|worried|concerned|^\s*(?:and\s+)?(?:what|which|how|is|are|will|does|do|can|could|would)\b", clause, re.IGNORECASE)
        or re.search(re.escape(clause.strip()) + r"\s*[?？]", message))


def affirmed_residential_reference(message: str, value: str) -> bool:
    """A quoted name's housing role is independent of catalog membership."""
    entity = entity_pattern(value)
    patterns = [
        r"\b(?:room|bedroom|home|unit|flat|apartment|live|living|stay|rent)\b[^,.;。；]{0,32}\b(?:in|near|around)\s+" + entity,
        r"(?:住在|租在)\s*" + entity,
        r"(?:想|要|希望)在\s*" + entity + r".{0,12}(?:租|住|找房)",
    ]
    for clause in requirement_clauses(message):
        for pattern in patterns:
            match = re.search(pattern, clause, re.IGNORECASE)
            if match and not re.search(r"不想|不需要|不用|不必|不要|don't|do not|not", clause[max(0,match.start()-24):match.start()], re.IGNORECASE):
                return True
    return False


def is_place_location_query(text: str) -> bool:
    return bool(re.search(r"在哪(?:里|儿)?|哪里|where.{0,80}\b(?:is|located)\b|where is|where's|where.{0,30}\?", text, re.IGNORECASE))


def private_bedroom_not_unit_size(clause: str) -> bool:
    return bool(re.search(r"独享(?:一间)?卧室|独立卧室|private (?:bed)?room|own bedroom|(?:自己|独自|一个人)住(?:的)?(?:一间)?房间", clause, re.IGNORECASE)
        and not re.search(r"整租|整套|whole unit|entire (?:unit|home|flat)|apartment.{0,20}bedrooms?|flat.{0,20}bedrooms?|(?:[0-9]+|one|two|three|four|five)[- ]+bedrooms?\s+(?:apartment|flat|unit)|房子有|房屋有", clause, re.IGNORECASE))
