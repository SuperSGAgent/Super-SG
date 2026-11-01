"""Conservative comparison diversity, never physical-room entity resolution."""
import re
from difflib import SequenceMatcher

from api.domain.room_quality import room_quality


def _normalized(text):
    return re.sub(r'[^\w\u3400-\u9fff]+', '', str(text or '').casefold())


def _signature(row):
    facts = getattr(row, 'advisor_evidence', None)
    address = _normalized(getattr(row, 'address', ''))
    amount = getattr(row, 'monthly_rent_sgd', None)
    if (len(address) < 5 or amount is None or facts is None
            or getattr(facts, 'multiple_addresses', True) or getattr(facts, 'privacy_conflict', True)):
        return None
    offers = tuple(sorted((str(o.monthly_total), str(o.occupants), str(o.occupant_limit), o.period_basis)
        for o in facts.advertised_offers if o.monthly_total is not None))
    if not offers:
        return None
    description = getattr(row, 'description', '') or ''
    title = getattr(row, 'title', '') or ''
    # A tiny polarity/number/room change must not disappear in the similarity
    # score of a long boilerplate ad. Unknown source facts are not normalized
    # into a positive match; distinct explicit room identifiers remain distinct.
    policies = tuple(_normalized(clause) for clause in re.split(r'[，,。；;\n•🚫📌]', description)
        if re.search(r'禁止|不可|不能|不准|限|允许|同住|访客|煮饭|宠物|吸烟|\b(?:no|only|allow|landlord|owner|lease|minimum)\b', clause, re.IGNORECASE))
    rooms = tuple(sorted({match.casefold() for match in re.findall(
        r'普通房|主人房|小房|\b(?:common|master|small)\s+room\b|\bstudio\b',
        title + '\n' + description, re.IGNORECASE)}))
    unit_title = re.sub(r'\b\d+(?:[-–]\d+)?\s*(?:pax|persons?|people)\b|[一二两12](?:个|位|名)?人',
        '', title, flags=re.IGNORECASE)
    unit = tuple(re.findall(r'(?:房号|房號|房间|room|unit|#)\s*[-:#]?\s*([A-Za-z]|\d+[A-Za-z]?)(?![A-Za-z0-9])',
        unit_title, re.IGNORECASE))
    quality = tuple(sorted((feature.feature, str(feature.value)) for feature in room_quality(row).features))
    normalized_fields = tuple(str(getattr(row, field, None)) for field in
        ('max_occupants', 'landlord_resident', 'utilities_included', 'cooking_allowed',
         'private_bathroom', 'two_occupants_allowed', 'two_occupant_rent_sgd'))
    return address, str(amount), facts.privacy, offers, policies, rooms, unit, quality, normalized_fields


def _similar_copy(left, right):
    a, b = (_normalized(getattr(row, 'description', '')) for row in (left, right))
    if not 80 <= min(len(a), len(b)) or max(len(a), len(b)) > 12000:
        return False
    numbers = [tuple(value.replace(',', '') for value in re.findall(r'\d+(?:[.,]\d+)*',
        getattr(row, 'description', '') or '')) for row in (left, right)]
    if numbers[0] != numbers[1]:
        return False
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= .985


def likely_advertisement_family(left, right):
    """Same quote/terms and near-identical substantial copy, not address alone."""
    if (_normalized(getattr(left, 'address', '')) != _normalized(getattr(right, 'address', ''))
            or getattr(left, 'monthly_rent_sgd', None) != getattr(right, 'monthly_rent_sgd', None)):
        return False
    first = _signature(left)
    return first is not None and first == _signature(right) and _similar_copy(left, right)


def comparison_families(rows, *, check_work=None):
    """Stable first representative; immutable records and all IDs are retained."""
    groups, buckets = [], {}
    check = check_work or (lambda: None)
    for row in rows:
        check()
        signature = _signature(row)
        bucket = buckets.setdefault(signature, []) if signature is not None else []
        group = None
        for family in bucket:
            check()
            if _similar_copy(family[0], row):
                group = family
                break
        if group is None:
            group = [row]
            groups.append(group)
            bucket.append(group)
        else:
            group.append(row)
    return tuple(tuple(family) for family in groups)


def diverse_rows(rows, *, check_work=None):
    return [family[0] for family in comparison_families(rows, check_work=check_work)]
