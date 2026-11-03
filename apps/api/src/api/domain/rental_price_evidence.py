"""Pure source-local monthly price proofs shared by every rental consumer.

These are advertisement claims, not live availability or agreed final rent.
Original source text is never rewritten to manufacture a coherent offer.
"""
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.domain.advertised_offers import (
    advertised_offers,
    direct_party_variants,
    price_party_relation,
)


class PriceSourceSpan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    field: Literal["title", "description"]
    start: int
    end: int
    quote: str


class SourceMonthlyPriceProof(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    amount: Decimal
    room: str | None = None
    occupants: int | None = None
    period_basis: Literal["explicit_month", "document_monthly_context"]
    quote: str
    source_spans: tuple[PriceSourceSpan, ...]
    period_context: str | None = None
    authority: Literal["raw_advertisement_not_final_rent"] = "raw_advertisement_not_final_rent"


def _make_proof(row, text, amount, room, party, ranges, basis, *, period_context=None):
    title = getattr(row, "title", "") or ""
    spans = []
    for start, end in ranges:
        for field, offset, source in (("title", 0, title),
            ("description", len(title) + 1, getattr(row, "description", "") or "")):
            left, right = max(start, offset), min(end, offset + len(source))
            if left < right:
                spans.append(PriceSourceSpan(field=field, start=left-offset, end=right-offset,
                    quote=source[left-offset:right-offset]))
    first = ranges[0] if ranges else (0, 0)
    return SourceMonthlyPriceProof(amount=amount, room=room, occupants=party,
        period_basis=basis, quote=text[slice(*first)], source_spans=tuple(spans),
        period_context=period_context)


NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d{1,5})(?:\.\d{1,2})?'
MONEY = rf'(?:S\$|SGD\s*\$?|\$|＄)?\s*(?P<amount>{NUMBER})'
MONTH = r'(?:/\s*(?:月|mo(?:nth)?s?\b|mth\b)|每个?月|一个月|per\s+month\b|monthly\b|pcm\b)'
SUFFIX = re.compile(rf'(?<![\d,.]){MONEY}\s*(?:新币|新幣|新元|元)?\s*{MONTH}', re.IGNORECASE)
PREFIX = re.compile(rf'(?:月租|每月(?:房租|租金)?|monthly\s+(?:rent|price)|rent\s+per\s+month)\s*(?:[:：=]|为|是|约|大概|广告|报价|\s)*{MONEY}', re.IGNORECASE)
ROOMS = {'small': r'小房(?:间)?|small\s+(?:bed)?room',
         'common': r'普通房(?:间)?|common\s+(?:bed)?room',
         'master': r'主人房|master\s+(?:bed)?room',
         'studio': r'\bstudio\b|整套|whole\s+unit'}
BREAK = re.compile(r'[。；;\n，•]|,(?!\d{3}(?:\D|$))')


@dataclass(frozen=True)
class PriceClaim:
    amount: Decimal
    start: int
    end: int
    number_start: int
    number_end: int


def _budget_restatement_context(sentence):
    """No-I/O disclaimers are not offer assertions in a saved-budget receipt.

    This is an answer-only classification view, not a source rewrite or a
    control/permission proof. Unknown clause suffixes and all other clauses
    remain visible to the existing offer exclusions.
    """
    characters = list(sentence)
    left = 0
    for boundary in (*BREAK.finditer(sentence), None):
        right = boundary.start() if boundary else len(sentence)
        if re.fullmatch(
                r'\s*(?:(?:这次|本轮|这一轮)\s*)?(?:我\s*)?'
                r'(?:不|不会|不要|不再)\s*(?:(?:重新|再次|新)\s*)?'
                r'(?:查|搜索|查询|检索|读取)\s*(?:新的?\s*)?(?:广告|房源)\s*',
                sentence[left:right]):
            characters[left:right] = ' ' * (right - left)
        left = boundary.end() if boundary else len(sentence)
    return ''.join(characters)


def monthly_claims(text, *, source_names=(), answer_cost_basis=False, factual_examples=False, accepted_budget=None):
    claims = {}
    for pattern in (SUFFIX, PREFIX):
        for match in pattern.finditer(text):
            start, end = match.span('amount')
            # A temporal/budget restatement is not an advertisement assertion.
            left = max((m.end() for m in BREAK.finditer(text[:match.start()])), default=0)
            prefix = text[left:match.start()]
            budgets = list(re.finditer(r'预算|預算|上限|最高|最多|目标|目標|不超过|不超過|\b(?:budget|ceiling|cap|goal|maximum|limit)\b', prefix, re.IGNORECASE))
            # Only a direct goal restatement is exempt. 'Within budget, this
            # room costs...' remains an advertisement assertion to validate.
            source_context = (any(name.casefold() in prefix.casefold() for name in source_names)
                or re.search(r'广告|房源|这套|这间|普通房|小房|主人房|\b(?:room|listing|advertisement|house|view)\b', prefix, re.IGNORECASE))
            goal_prefix = prefix[budgets[-1].end():] if budgets else ''
            if answer_cost_basis:
                # Answer-only cost basis; raw advertisement proof keeps the
                # strict default. This is not an arbitrary budget keyword waiver.
                goal_prefix = re.sub(r'(?:含|包|连)(?:水电网|水电|水费和电费)', '', goal_prefix)
            if budgets and not source_context and re.fullmatch(r'(?:\s|[:：=]|仍|还是|保持|是|为|约|大概|降到|降至|降低到|提高到|提高至|增加到|调整到|调整为|总月租|月租|房租|租金|每月|每个月|新币|新元|S\$|SGD|\$|is|of|about|monthly|rent)*',
                    goal_prefix, re.IGNORECASE):
                continue
            if (answer_cost_basis and accepted_budget is not None
                    and Decimal(match.group('amount').replace(',', '')) == Decimal(str(accepted_budget))):
                # A saved requirement can be restated alongside other fields,
                # without enumerating every connective in natural language.
                # Numeric equality alone never authorizes an actual offer.
                sentence_left = max((m.end() for m in re.finditer(r'[。！？!?\n]', text[:match.start()])), default=0)
                sentence_right = next((m.start() for m in re.finditer(r'[。！？!?\n]', text) if m.start() >= match.end()), len(text))
                sentence = text[sentence_left:sentence_right]
                budget_context = _budget_restatement_context(sentence)
                sentence_budgets = re.search(r'预算|預算|(?:房租|月租|租金)上限|\b(?:budget|ceiling|cap|goal|maximum|limit)\b', text[sentence_left:match.start()], re.IGNORECASE)
                if (sentence_budgets and not source_context
                        and not any(name.casefold() in sentence.casefold() for name in source_names)
                        and not any(re.search(pattern, budget_context, re.IGNORECASE) for pattern in ROOMS.values())
                        and not re.search(r'独立房|单间|套房|床位|(?:是|为).{0,20}的租金|\b(?:bedspace|bedroom|room|unit)\b', budget_context, re.IGNORECASE)
                        and not re.search(r'这[套间个]|那[套间个]|该房|此房|本房|房源|广告|报价|地址|出租|可租|有房|找到|找到了|租到|租下|拿下|可用|供应|已确认|推荐|适合你|成交|\b(?:listing|advertisement|available|this room|that room|address|offer|found|rentable|quoted|confirmed|recommend)\b', budget_context, re.IGNORECASE)):
                    continue
            if (answer_cost_basis and not source_context
                    and re.match(r'\s*(?:新币|新元|元|SGD)?\s*(?:的)?\s*(?:预算|預算|上限)(?!房)', text[match.end():])):
                # Budget may follow its monthly amount. Do not constrain the
                # hypothetical/discussion wording, but retain an earlier named
                # or specific offer antecedent across the sentence's commas.
                sentence_left = max((m.end() for m in re.finditer(r'[。！？!?\n]', text[:match.start()])), default=0)
                sentence_right = next((m.start() for m in re.finditer(r'[。！？!?\n]', text) if m.start() >= match.end()), len(text))
                antecedent = text[sentence_left:match.start()]
                postcedent = text[match.end():sentence_right]
                if (not any(name.casefold() in text[sentence_left:sentence_right].casefold() for name in source_names)
                        and not re.search(r'这[套间个]|那[套间个]|该房|此房|本房|房源|广告|出租|可租|有房|推荐|适合你|地址|报价|已确认|\b(?:listing|advertisement|this room|that room|address)\b', antecedent, re.IGNORECASE)
                        and not re.search(r'这[套间个]|那[套间个]|(?:这|那)些房源|该房|此房|本房|报价|已确认|地址|\b(?:this room|that room|this listing|that listing|quoted|confirmed|address)\b', postcedent, re.IGNORECASE)):
                    continue  # "讨论每月700新元的预算" is not an offer.
            if factual_examples and re.fullmatch(r'\s*(?:例如|比如|举例(?:来说)?|假设|假如|假定|for example)\s*', prefix, re.IGNORECASE):
                # Exempt this arithmetic example only, never a whole factual
                # answer. Any actual/named offer in its sentence stays grounded.
                sentence_left = max((m.end() for m in re.finditer(r'[。！？!?\n]', text[:match.start()])), default=0)
                sentence_right = next((m.start() for m in re.finditer(r'[。！？!?\n]', text) if m.start() >= match.end()), len(text))
                sentence = text[sentence_left:sentence_right]
                tail = text[match.end():sentence_right]
                clauses = re.split(r'[；;]', tail)
                # Recognize the calculation relation, not a fixed wording of
                # signing time, copula or ancillary fee advice. One adjacent
                # deposit/prepayment sum, one amount, mathematically two rents.
                arithmetic = re.fullmatch(rf'\s*(?:新币|新元|元|SGD)?\s*[，,]\s*'
                    rf'(?P<calculation>[^\d；;。！？!?\n]{{1,80}}?)'
                    rf'(?:S\$|SGD\s*\$?|\$|＄)?\s*(?P<total>{NUMBER})\s*(?:新币|新元|元|SGD)?\s*', clauses[0])
                calculation = arithmetic.group('calculation') if arithmetic else ''
                fee_clauses = all(len(clause) <= 160 and re.match(
                    r'\s*(?:(?:其他|额外|另外)(?:费用|收费)|中介费|印花税|水电|水费|电费|网费)', clause)
                    for clause in clauses[1:])
                if (arithmetic and fee_clauses
                        and re.search(r'这两项|两者|押金|预付|首月', calculation)
                        and re.search(r'合计|总计|总共|共|加起来', calculation)
                        and not re.search(r'不|没|无|非|未|少于|多于|高于|低于|大于|小于|超过|超出|至少|至多|最少|最多|[<>≠≤≥]', calculation)
                        and Decimal(arithmetic.group('total').replace(',', '')) == 2 * Decimal(match.group('amount').replace(',', ''))
                        and not any(name.casefold() in sentence.casefold() for name in source_names)
                        and not re.search(r'这[套间个]|那[套间个]|该房|此房|房源|广告|出租|可租|有房|推荐|适合你|地址|报价|已确认|独立房间|普通房|主人房|\b(?:listing|advertisement|available|this room|that room|address|recommend)\b', sentence, re.IGNORECASE)):
                    continue
            if re.match(r'\s*(?:分钟|分鐘|小时|小時|秒|年|日|天|个?月|minutes?\b|hours?\b|seconds?\b)', text[end:], re.IGNORECASE):
                continue
            claims[(start, end)] = PriceClaim(Decimal(match.group('amount').replace(',', '')),
                match.start(), match.end(), start, end)
    return tuple(sorted(claims.values(), key=lambda c: c.start))


def room_scope(text, at):
    start = max((m.end() for m in BREAK.finditer(text[:at])), default=0)
    prefix = text[start:at][-100:]
    mentions = [(match.start(), name) for name, pattern in ROOMS.items()
                for match in re.finditer(pattern, prefix, re.IGNORECASE)]
    return max(mentions)[1] if mentions else None


def party_scope(text, at, end=None):
    start = max((m.end() for m in BREAK.finditer(text[:at])), default=0)
    local = text[start:at]
    patterns = {
        2: r'双人|[两二](?:个|位|名)?(?:人|女生|男生|租客)|情侣|夫妻|(?<!\d)2\s*(?:个|位|名)?(?:人|女生|男生|租客)|\b(?:2\s*(?:pax|persons?|people)|couple|two people)\b',
        1: r'单人|一(?:个|位|名)?(?:人|女生|男生|租客)|(?<!\d)1\s*(?:个|位|名)?(?:人|女生|男生|租客)|\b(?:1\s*(?:pax|persons?)|single occupancy)\b',
    }
    matches = sorted((m.start(), m.end(), count) for count, pattern in patterns.items()
        for m in re.finditer(pattern, local, re.IGNORECASE))
    party = matches[-1][2] if matches else None
    if len(matches) > 1 and matches[-2][2] != party:
        gap = local[matches[-2][1]:matches[-1][0]]
        if re.fullmatch(r'\s*(?:或|和|及|/|or|and)\s*', gap, re.IGNORECASE):
            party = 0  # Ambiguous alternatives are not one party total.
    if end is not None:
        postfix = re.match(r'\s*[（(]([^）)\n]{1,50})[）)]', text[end:])
        if postfix:
            counts = {count for count, pattern in patterns.items()
                if re.search(pattern, postfix.group(1), re.IGNORECASE)}
            if counts:
                after = next(iter(counts)) if len(counts) == 1 else 0
                party = after if party is None or party == after else 0
    return party


def _source_monthly_price_proofs(row):
    """Re-use the advertised-offer parser on exact source-local monthly quotes.

    Localizing explicit amounts avoids a room's month suffix authorizing another
    bare amount elsewhere in the parser's larger paragraph-sized source span.
    """
    text = (getattr(row, 'title', '') or '') + '\n' + (getattr(row, 'description', '') or '')
    all_offers = advertised_offers(text)
    kinds = {name for name, pattern in ROOMS.items() if re.search(pattern, text, re.IGNORECASE)}
    markers = re.compile('|'.join(ROOMS.values()) + r'|单人|双人|情侣|夫妻|(?<!\d)[12]\s*(?:人|pax)', re.IGNORECASE)
    for claim in monthly_claims(text):
        left = max((m.end() for m in BREAK.finditer(text[:claim.start])), default=0)
        right = next((m.start() for m in BREAK.finditer(text) if m.start() >= claim.end), len(text))
        before = [m.start() for m in markers.finditer(text) if left <= m.start() < claim.number_start]
        if before:
            left = max(before)
        after = [m.start() for m in markers.finditer(text) if claim.end <= m.start() < right]
        if after:
            right = min(after)
        local = text[left:right]
        local_party, unresolved_party = price_party_relation(local,
            claim.number_start - left, claim.number_end - left)
        if unresolved_party:
            continue
        offers = (*advertised_offers(local), *direct_party_variants(local, 0))
        for offer in offers:
            if offer.monthly_total == claim.amount:
                room = room_scope(text, claim.number_start)
                if room is None and len(kinds) == 1:
                    room = next(iter(kinds))
                party = offer.occupants or offer.occupant_limit
                if party is None:
                    # Only this amount's same local raw occurrence can supply
                    # a party, never a paragraph-wide offer containing an inquiry.
                    party = local_party
                yield _make_proof(row, text, claim.amount, room, party, ((left, right),), "explicit_month")
    # A sole coherent party-price quote with explicit document monthly context
    # stays readable, but cannot bridge different room variants in one ad.
    if len(kinds) > 1:
        return
    for offer in all_offers:
        if offer.period_basis == 'document_monthly_context' and offer.monthly_total is not None:
            yield _make_proof(row, text, offer.monthly_total, next(iter(kinds), None),
                offer.occupants or offer.occupant_limit, offer.source_spans,
                "document_monthly_context", period_context=offer.period_context)



def source_monthly_price_proofs(row) -> tuple[SourceMonthlyPriceProof, ...]:
    proofs = _source_monthly_price_proofs(row)
    return tuple({(p.amount, p.room, p.occupants, p.period_basis,
        tuple((s.field, s.start, s.end) for s in p.source_spans)): p for p in proofs}.values())


def compatible_monthly_price_proofs(row, *, occupants, amount=None) -> tuple[SourceMonthlyPriceProof, ...]:
    facts = getattr(row, "advisor_evidence", None)
    if facts and (facts.multiple_addresses or facts.privacy_conflict):
        return ()
    whole_unit = getattr(facts, "privacy", None) == "whole_unit"
    return tuple(p for p in source_monthly_price_proofs(row)
        if (amount is None or p.amount == Decimal(str(amount)))
        and (occupants is None or p.occupants == occupants
             or p.occupants is None and (occupants == 1 or whole_unit)))


def source_proofs(row):
    """Legacy tuple projection; no independent parser or evidence authority."""
    for proof in source_monthly_price_proofs(row):
        yield proof.amount, proof.room, proof.occupants
