"""Read-time, source-span-bound advertised offers; never current vacancy facts.

Only explicit person/amount/month associations are executable. Ambiguous ranges,
multiple premises and per-person quotes are not household price evidence.
"""
import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict


class AdvertisedOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    occupants: int | None = None
    monthly_total: Decimal | None = None
    occupant_limit: int | None = None
    text: str
    period_basis: Literal["explicit_month", "document_monthly_context"] = "explicit_month"
    period_context: str | None = None
    source_spans: tuple[tuple[int, int], ...] = ()


_PEOPLE = r"(?:双人/情侣|单人|双人|情侣|夫妻|一(?:个|位)?人|两(?:个|位)?人|二(?:个|位)?人|[12]\s*(?:个?人|pax|persons?|people)|single(?: occupancy)?|two (?:people|persons?)|couple)"
_MONTH = r"(?:一个月|每个?月|月租|/\s*月|/\s*(?:mo(?:nth)?|mth)\b|per\s+month|monthly|pcm\b)"
_AMOUNT = r"(?<![\d,])(?:S\$|SGD|\$)?\s*(?P<amount>(?:\d{1,3}(?:,\d{3})+|\d{3,5})(?:\.\d{1,2})?)(?![\d,])"



def price_party_relation(text: str, amount_start: int, amount_end: int) -> tuple[int | None, bool]:
    """Source-local supported party binding, plus an unresolved qualifier fence.

    Explicit unsupported counts are NOT new household support. Their directly
    qualified amount is unresolved, never the unqualified-singleton fallback.
    An inquiry for another party cannot qualify the preceding quoted amount.
    """
    counted = list(re.finditer(
        r"[零〇一二两三四五六七八九十百\d]+\s*(?:个|位|名)?(?:人|女生|男生|租客)|"
        r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:pax|persons?|people)\b",
        text, re.IGNORECASE))
    people = counted + [person for person in re.finditer(_PEOPLE, text, re.IGNORECASE)
        if not any(other.start() <= person.start() and person.end() <= other.end() for other in counted)]
    supported, unresolved, inquiry = set(), False, False
    for person in people:
        gap = (text[person.end():amount_start] if person.end() <= amount_start else
            text[amount_end:person.start()] if amount_end <= person.start() else "unlinked")
        if len(gap) > 35 or re.sub(
            r"入住|住|租金|月租|租|总共|合计|总计|每个?月|一个月|for|rent|total|monthly|per month|"
            r"welcome|1\s*房|one room|SGD|S\$|\$|at|is|[\s,，:：=()（）/]", "", gap, flags=re.IGNORECASE):
            continue
        if person.start() >= amount_end and re.match(
                r"\s*(?:价格|租金|价|房租)?\s*(?:请询问|请咨询|另询|询价|面议)|"
                r"\s*(?:price|rent)?\s*(?:on\s+(?:request|enquiry|inquiry)|please\s+(?:ask|enquire))",
                text[person.end():], re.IGNORECASE):
            inquiry = True
            continue
        word = person.group().strip()
        explicit = re.match(r"([零〇一二两三四五六七八九十百\d]+)\s*(?:个|位|名)?(?:人|女生|男生|租客)$", word)
        if explicit:
            count = {'1': 1, '一': 1, '2': 2, '二': 2, '两': 2}.get(explicit.group(1))
            if count is None:
                unresolved = True
            else:
                supported.add(count)
        elif re.fullmatch(_PEOPLE, word, re.IGNORECASE):
            supported.add(2 if re.match(r"两|二|双|情侣|夫妻|2|two|couple", word, re.IGNORECASE) else 1)
        else:
            unresolved = True
    if unresolved or len(supported) > 1:
        return None, True
    if supported:
        return next(iter(supported)), False
    return None, inquiry

def short_rate_evidence(text: str) -> bool:
    """A short-period rental rate, not daily amenities or hourly cleaning."""
    if re.search(
        r"日租|小时房|钟点房?|过夜\s*\d|\d+\s*小时\s*[$＄]?\s*\d",
        text, re.IGNORECASE,
    ):
        return True
    money = r"(?:S\$|SGD\s*\$?|[$＄])\s*\d[\d,.]*"
    period = r"(?:daily|nightly|hourly|per\s+(?:day|night|hour)|/\s*(?:day|night|hour))\b"
    return bool(re.search(
        money + r"\s*(?:per room\s*)?" + period + r"|"
        + period + r"\s*[:=–—-]?\s*" + money + r"|"
        r"(?<![A-Za-z])(?:daily|nightly|hourly)\s+(?:(?:room|rental|accommodation)\s+)?(?:rates?|rent|prices?|charges?)\b|"
        r"(?<![A-Za-z])(?:daily|nightly|hourly)\s+(?:room|stay|accommodation)\b(?!\s+(?:cleaning|maintenance|services?))|"
        r"\b(?:rates?|rent|prices?|charges?)\s*(?:are|is|:)?\s*" + money + r"\s*" + period,
        text, re.IGNORECASE,
    ))


def direct_party_variants(clause: str, offset: int) -> tuple[AdvertisedOffer, ...]:
    """Only separately explicit party/month totals for the same room offer.

    A pair never borrows a period from another pair or a price from another
    room. Association uncertainties are left unresolved rather than guessed.
    """
    if re.search(r"两间|2\s*间|两个房间|另有|另外|two (?:rooms|bedrooms)|another room", clause, re.IGNORECASE):
        return ()
    room_kinds = set(re.findall(
        r"普通房|主人房|小房(?:间)?|common room|master room|small room|studio",
        clause, re.IGNORECASE))
    if len({kind.casefold() for kind in room_kinds}) > 1:
        return ()
    if re.search(rf"{_PEOPLE}\s*(?:或|和|或者|or|and)\s*{_PEOPLE}", clause, re.IGNORECASE):
        return ()
    link = r"(?:\s|[,，:：=]|入住|住|租金|月租|租|总共|合计|总计|for|rent|total|at|is)*"
    patterns = (
        rf"(?P<party>{_PEOPLE}){link}{_AMOUNT}\s*(?:新币|新幣|新元|元)?\s*{_MONTH}",
        rf"{_AMOUNT}\s*(?:新币|新幣|新元|元)?\s*{_MONTH}\s*[(（]?\s*(?P<party>{_PEOPLE})(?:\s*/\s*Couple)?\s*[)）]?",
    )
    found = []
    for pattern in patterns:
        for match in re.finditer(pattern, clause, re.IGNORECASE):
            before = clause[max(0, match.start()-24):match.start()]
            after = clause[match.end():match.end()+24]
            if (re.search(r"(?:押金|水电|电费|网费|deposit|utilities|electricity|wifi|internet)\s*[:：]?\s*$", before, re.IGNORECASE)
                    or re.match(r"\s*(?:押金|deposit|per\s+(?:person|pax)|/pax)", after, re.IGNORECASE)):
                continue
            count = 2 if re.match(r"两|二|双|情侣|夫妻|2|two|couple", match.group("party"), re.IGNORECASE) else 1
            found.append(AdvertisedOffer(occupants=count,
                monthly_total=Decimal(match.group("amount").replace(",", "")),
                text=match.group(), source_spans=((offset+match.start(), offset+match.end()),)))
    if any(not any(a <= person.start()+offset and person.end()+offset <= b
            for offer in found for a, b in offer.source_spans)
            for person in re.finditer(_PEOPLE, clause, re.IGNORECASE)):
        return ()
    # An overlapping party/price association is not two coherent alternatives.
    for i, left in enumerate(found):
        for right in found[i+1:]:
            a, b = left.source_spans[0], right.source_spans[0]
            if max(a[0], b[0]) < min(a[1], b[1]) and (left.occupants, left.monthly_total) != (right.occupants, right.monthly_total):
                return ()
    return tuple({(offer.occupants, offer.monthly_total, offer.source_spans): offer for offer in found}.values())


def advertised_offers(text: str, *, multiple_addresses: bool = False) -> tuple[AdvertisedOffer, ...]:
    if multiple_addresses:
        return ()
    offers = []
    for clause_span in re.finditer(r"[^。；;\n]+", text):
        clause = clause_span.group()
        if re.search(r"不是|不接受|不出租|\bnot\b|\bno\b", clause, re.IGNORECASE):
            continue
        # Do not interpret ranges, nightly rents or per-person prices as totals.
        if re.search(r"每人|每位|per\s+(?:person|pax)|/pax|\d\s*[-~–—至到]\s*\d", clause, re.IGNORECASE) or short_rate_evidence(clause):
            continue
        persons = list(re.finditer(_PEOPLE, clause, re.IGNORECASE))
        counts = {2 if re.match(r"两|二|双|情侣|夫妻|2|two|couple", p.group(), re.IGNORECASE) else 1 for p in persons}
        limit = None
        if re.search(r"(?:仅限|只限|限住|最多|招)\s*(?:一(?:个|位)?|1)\s*(?:人|男生|女生)|(?:one|1)\s+(?:person|pax)\s+only|single occupancy only", clause, re.IGNORECASE):
            limit = 1
        if len(counts) > 1:
            offers.extend(direct_party_variants(clause, clause_span.start()))
            continue
        count = next(iter(counts), None)
        patterns = (
            rf"{_AMOUNT}\s*(?:新币|新幣|新元|元)?\s*{_MONTH}",
            rf"{_MONTH}\s*(?:租金|房租|租|rent)?\s*[:：]?\s*{_AMOUNT}",
        )
        matches = [m for pattern in patterns for m in re.finditer(pattern, clause, re.IGNORECASE)
                   if not re.search(r"(?:水电|电费|网费|押金|停车|utilities|internet|wifi|deposit|parking)\s*(?:费|费用|charges?|cost)?\s*[:：]?\s*$", clause[max(0, m.start()-24):m.start()], re.IGNORECASE)]
        amounts = {Decimal(m.group("amount").replace(",", "")) for m in matches}
        if count is not None:
            # A landlord/other tenants mentioned elsewhere in a sentence do not
            # establish the offered room's party size. Require a direct quote link.
            def linked(person, amount, clause=clause):
                gap = (clause[person.end():amount.start("amount")] if person.end() <= amount.start("amount") else
                       clause[amount.end():person.start()] if amount.end() <= person.start() else "unlinked")
                return len(gap) <= 35 and not re.sub(
                    r"入住|住|租金|月租|租|总共|合计|总计|每个?月|一个月|for|rent|total|monthly|per month|welcome|SGD|S\$|\$|at|is|[\s,，:：=]", "", gap, flags=re.IGNORECASE)
            if not any(linked(person, amount) for person in persons for amount in matches):
                count = None
        if len(amounts) == 1:
            relations = [price_party_relation(clause, *match.span("amount")) for match in matches]
            if any(unresolved for _, unresolved in relations):
                continue
            linked_counts = {party for party, _ in relations if party is not None}
            count = next(iter(linked_counts)) if len(linked_counts) == 1 else None
            offers.append(AdvertisedOffer(occupants=count, monthly_total=amounts.pop(),
                occupant_limit=limit, text=clause.strip(), source_spans=((
                    clause_span.start() + len(clause) - len(clause.lstrip()),
                    clause_span.end() - len(clause) + len(clause.rstrip())),)))
        elif limit is not None:
            offers.append(AdvertisedOffer(occupants=1, occupant_limit=limit, text=clause.strip()))
    if not any(o.monthly_total is not None for o in offers):
        contextual = contextual_monthly_offer(text)
        if contextual is not None:
            offers.append(contextual)
    return tuple(offers)


def contextual_monthly_offer(text: str) -> AdvertisedOffer | None:
    """A single party-price offer plus explicit rent-period context, not a guess.

    Different offers, nightly/per-person/range prices and deposit-only periods
    cannot supply a monthly household total. Raw observations remain unchanged.
    """
    context = re.search(r"(?:1|一|one)\s*(?:个)?\s*(?:月|month(?:'s)?)\s*(?:房租|租金|rent)(?![A-Za-z])", text, re.IGNORECASE)
    if context is None or short_rate_evidence(text) or re.search(r"周租|per\s+week", text, re.IGNORECASE):
        return None
    link = r"(?:\s|[,，:：=]|入住|住|租金|月租|租|总共|合计|总计|for|rent|total|SGD|S\$|\$|at|is|only|1\s*房|one room)*"
    quotes = []
    for match in re.finditer(rf"(?P<party>{_PEOPLE}){link}{_AMOUNT}", text, re.IGNORECASE):
        before, after = text[max(0, match.start()-20):match.start()], text[match.end():match.end()+24]
        if (re.search(r"(?:不是|不接受|不出租|not(?:\s+for)?|no|押金|水电|deposit|utilities)\s*$", before, re.IGNORECASE)
                or re.match(r"\s*(?:[-~至到]\s*\d|(?:per\s+(?:person|pax)|/pax)|押金|deposit)", after, re.IGNORECASE)):
            continue
        count = 2 if re.match(r"两|二|双|情侣|夫妻|2|two|couple", match.group("party"), re.IGNORECASE) else 1
        quotes.append((count, Decimal(match.group("amount").replace(",", "")), match))
    identities = {(count, amount) for count, amount, _ in quotes}
    if len(identities) != 1:
        return None
    count, amount, match = quotes[0]
    # A title or another sentence can quote a different rent without repeating
    # the party size. Do not let one linked phrase erase that contradiction.
    for price in re.finditer(r"(?:S\$|SGD|\$)\s*(\d[\d,]*(?:\.\d{1,2})?)", text, re.IGNORECASE):
        before = text[max(0, price.start()-24):price.start()]
        after = text[price.end():price.end()+20]
        expense = re.search(r"(?:押金|水电|网费|deposit|utilities|wifi)\s*[:：]?\s*$", before, re.IGNORECASE)
        if (not expense and not re.match(r"\s*(?:押金|deposit)", after, re.IGNORECASE)
                and Decimal(price.group(1).replace(",", "")) != amount):
            return None
    if price_party_relation(text, *match.span("amount")) != (count, False):
        return None
    return AdvertisedOffer(occupants=count, monthly_total=amount,
        text=match.group(), period_basis="document_monthly_context",
        period_context=context.group(), source_spans=(match.span(), context.span()))


def unique_offer_price(offers: tuple[AdvertisedOffer, ...], occupants: int | None) -> Decimal | None:
    values = {offer.monthly_total for offer in offers
              if offer.occupants == occupants and offer.monthly_total is not None}
    return next(iter(values)) if len(values) == 1 else None
