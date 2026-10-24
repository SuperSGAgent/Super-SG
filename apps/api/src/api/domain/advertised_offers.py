"""Read-time, source-span-bound advertised offers; never current vacancy facts.

Only explicit person/amount/month associations are executable. Ambiguous ranges,
multiple premises and per-person quotes are not household price evidence.
"""
import re
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class AdvertisedOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    occupants: int | None = None
    monthly_total: Decimal | None = None
    occupant_limit: int | None = None
    text: str


_PEOPLE = r"(?:单人|一(?:个|位)?人|两(?:个|位)?人|二(?:个|位)?人|[12]\s*(?:个?人|pax|persons?|people)|single(?: occupancy)?|two (?:people|persons?)|couple)"
_MONTH = r"(?:一个月|每个?月|月租|/\s*月|/\s*(?:mo(?:nth)?|mth)\b|per\s+month|monthly|pcm\b)"
_AMOUNT = r"(?<![\d,])(?:S\$|SGD|\$)?\s*(?P<amount>(?:\d{1,3}(?:,\d{3})+|\d{3,5})(?:\.\d{1,2})?)(?![\d,])"


def advertised_offers(text: str, *, multiple_addresses: bool = False) -> tuple[AdvertisedOffer, ...]:
    if multiple_addresses:
        return ()
    offers = []
    for clause in re.split(r"[。；;\n]", text):
        if re.search(r"不是|不接受|不出租|\bnot\b|\bno\b", clause, re.IGNORECASE):
            continue
        # Do not interpret ranges, nightly rents or per-person prices as totals.
        if re.search(r"每人|每位|per\s+(?:person|pax)|/pax|\d\s*[-~至到]\s*\d|日租|daily|nightly|/night", clause, re.IGNORECASE):
            continue
        persons = list(re.finditer(_PEOPLE, clause, re.IGNORECASE))
        counts = {2 if re.match(r"两|二|2|two|couple", p.group(), re.IGNORECASE) else 1 for p in persons}
        limit = None
        if re.search(r"(?:仅限|只限|限住|最多|招)\s*(?:一(?:个|位)?|1)\s*(?:人|男生|女生)|(?:one|1)\s+(?:person|pax)\s+only|single occupancy only", clause, re.IGNORECASE):
            limit = 1
        if len(counts) > 1:
            continue
        count = next(iter(counts), None)
        patterns = (
            rf"{_AMOUNT}\s*(?:新币|新幣|元)?\s*{_MONTH}",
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
            offers.append(AdvertisedOffer(occupants=count, monthly_total=amounts.pop(),
                                          occupant_limit=limit, text=clause.strip()))
        elif limit is not None:
            offers.append(AdvertisedOffer(occupants=1, occupant_limit=limit, text=clause.strip()))
    return tuple(offers)


def unique_offer_price(offers: tuple[AdvertisedOffer, ...], occupants: int | None) -> Decimal | None:
    values = {offer.monthly_total for offer in offers
              if offer.occupants == occupants and offer.monthly_total is not None}
    return next(iter(values)) if len(values) == 1 else None
