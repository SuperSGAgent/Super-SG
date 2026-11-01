"""Bounded source proof for explicit maximum-light-cooking advertisement claims."""
import re
from dataclasses import dataclass

from api.domain.preference_identity import state_identity
from api.services.rental_price_validation import ROOMS, room_scope
from api.services.rental_source_scope import claim_listing_scopes

ONLY_LIGHT = re.compile(r'(?:只能|只可|仅可|仅限|只限)(?:以)?\s*(?:小煮|简单煮)|(?<![A-Za-z])(?:light cooking only|only light cooking)(?![A-Za-z])', re.IGNORECASE)
NO_NORMAL = re.compile(r'(?:不能|不可(?:以)?|禁止|不允许)\s*(?:炒菜|煎炒炸)|\bno (?:stir[- ]?frying|frying)\b', re.IGNORECASE)
PERMISSION = re.compile(r'(?<![不无])(?:可(?:以)?|能|允许)\s*(?:小煮|简单煮)|\blight cooking (?:is )?allowed\b', re.IGNORECASE)
NEGATED = re.compile(r'(?:不是|并非|取消|不再|并不|\bnot|不)(?:说|要求|规定|限制为)?\s*$', re.IGNORECASE)


@dataclass(frozen=True)
class SourceClaim:
    start: int
    end: int


def _source_supports(row, room):
    text = (getattr(row, 'title', '') or '') + '\n' + (getattr(row, 'description', '') or '')
    kinds = {kind for kind, pattern in ROOMS.items() if re.search(pattern, text, re.IGNORECASE)}
    if len(kinds) > 1 and room is None:
        return False
    for pattern in (ONLY_LIGHT, NO_NORMAL):
        for match in pattern.finditer(text):
            if NEGATED.search(text[max(0, match.start()-12):match.start()]):
                continue
            source_room = room_scope(text, match.start())
            if source_room is None and len(kinds) == 1:
                source_room = next(iter(kinds))
            if room is not None and source_room != room:
                continue
            permissions = [m for m in PERMISSION.finditer(text)
                if not NEGATED.search(text[max(0, m.start()-12):m.start()])]
            if pattern is ONLY_LIGHT or any(
                    (room_scope(text, m.start()) or (next(iter(kinds)) if len(kinds) == 1 else None)) == source_room
                    for m in permissions):
                return True
    tags = getattr(getattr(row, 'advisor_evidence', None), 'source_tags', ())
    # Explicit global source tags cannot choose between multiple room variants.
    return len(kinds) <= 1 and (room is None or room in kinds) and any(
        ONLY_LIGHT.fullmatch(tag.quote.strip()) for tag in tags)


def validate_advertised_cooking_limits(answer, tools):
    from api.services.rental_advice_delivery import is_canonical_source_advice
    from api.services.rental_source_browse import is_canonical_source_browse
    from api.services.rental_source_consultation import is_canonical_source_consultation
    if (is_canonical_source_browse(answer, tools) or is_canonical_source_consultation(answer, tools)
            or is_canonical_source_advice(answer, tools)):
        return
    claims = [SourceClaim(*m.span()) for m in ONLY_LIGHT.finditer(answer.reply)
        if not NEGATED.search(answer.reply[max(0, m.start()-12):m.start()])]
    if not claims or not answer.listing_ids:
        return
    result = getattr(tools, 'search_result', None)
    if result is None or tools.search_identity != state_identity(tools.state):
        raise ValueError('ANSWER.COOKING_LIMIT_NOT_SOURCE_GROUNDED: current listing source required')
    cited = set().union(*(tools.source_listing_ids.get(c, set()) for c in answer.citations))
    cited &= set(answer.listing_ids) & tools.observed_listing_ids
    rows = [row for row in result.listings if row.listing_id in cited]
    for claim, candidates, invalid in claim_listing_scopes(answer, rows, claims):
        if (invalid or len(candidates) != 1 or not _source_supports(
                next(row for row in rows if row.listing_id in candidates), room_scope(answer.reply, claim.start))):
            raise ValueError('ANSWER.COOKING_LIMIT_NOT_SOURCE_GROUNDED: quote the exact cited cooking policy; permission for light cooking does not establish a maximum; normal cooking remains unconfirmed')
