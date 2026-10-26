"""Rental-only, source-bound decision evidence; not a new matcher or fact store.

Unknown/conflicting reports remain unknown. This record is shared by route
admission, exploration and model cards, rather than reinterpreted at each stage.
"""
import hashlib
import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict


class AdvertisedPriceField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    field: Literal["monthly_rent_sgd", "two_occupant_rent_sgd"]
    amount: Decimal
    status: str
    reference: str
    authority: Literal["normalized_advertisement_not_party_price"] = "normalized_advertisement_not_party_price"


class RestrictionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    condition: Literal["cooking", "roommate_occupant", "screening"]
    outcome: Literal["conflict", "unknown"]
    field: str
    quote: str
    span: tuple[int, int] | None = None
    reference: str


class RentalOfferEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    offer_id: str
    occupants: int | None
    monthly_total: Decimal | None
    quote: str
    source_spans: tuple[tuple[int, int], ...]
    period_basis: str
    period_context: str | None = None
    accommodation_scope: Literal["single_room_advertisement", "unresolved_within_advertisement"]


class RentalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    listing_id: str
    observation_id: str
    automatic_route: Literal["eligible_for_measurement", "excluded_known_conflict"]
    restrictions: tuple[RestrictionEvidence, ...] = ()
    advertised_fields: tuple[AdvertisedPriceField, ...] = ()
    comparable_monthly_total: Decimal | None = None
    price_status: Literal["comparable", "conflict", "party_or_period_unknown"]
    offers: tuple[RentalOfferEvidence, ...] = ()
    price_issues: tuple[str, ...] = ()
    unknown_is_not_match: bool = True


def reported_roommate(reports, *, accepted=()):
    """Only literal occupant reports; no inference from names/landlords/examples."""
    role_change = re.compile(r"(?:帮|替|给).{0,6}(?:妹妹|姐姐|弟弟|哥哥|朋友|父母|家人|同事).{0,6}(?:找|租|住)|不是我(?:自己|本人)?(?:入)?住|入住(?:人|者)(?:换|改)")
    def changed(report):
        return bool(role_change.search(report)
            and not re.search(r"假设|如果|例如|比如|whether|suppose", report, re.IGNORECASE)
            and (not re.search(r"[?？]", report) or re.search(r"更正|不是我|入住(?:人|者)(?:换|改)", report)))
    changes = [i for i, report in enumerate(reports) if changed(report)]
    target_only = bool(changes or any(changed(q) for q in accepted))
    sources = tuple(reports[changes[-1]:]) if changes else tuple(reports) if target_only else (*reports, *accepted)
    count = r"(?:(?:[12两一]个)|一位|两位|俩)?\s*"
    target = rf"入住(?:人|者)(?:是|为)?\s*{count}"
    subject = target if target_only else rf"(?:我(?:们)?\s*(?:是)?\s*{count}|{target}|我和(?:姐姐|妹妹|哥哥|弟弟|朋友|同事|室友|伴侣)(?:两个|两位|俩))"
    found = set()
    for report in sources:
        for clause in re.split(r"[，,。；;\n]", report):
            if re.search(r"假设|如果|要是|比如|例如|不是|并非|不确定|whether|suppose|if\b|[?？]", clause, re.IGNORECASE):
                continue
            for match in re.finditer(subject + r"(女生|男生|女性|男性)", clause):
                found.add("female" if match.group(1) in {"女生", "女性"} else "male")
    # Contradictory or changed reports require clarification, not a silent guess.
    return next(iter(found)) if len(found) == 1 else None


def explicit_conflict_inspection(message):
    """An explicit exception authorizes measurement, never suitability or edits."""
    if re.search(r"不要|不用|别查|别算|先不|假设|例如|比如", message):
        return False
    return bool(re.search(r"即使|虽然|不符合|还是想|仍想|也想", message)
        and re.search(r"不符合|不能煮|不可煮|禁煮|限男|限女|只招|不适合", message)
        and re.search(r"查|算|计算|看看", message)
        and re.search(r"通勤|路程|路线|多久", message))


def decision_evidence(row, state, *, reports=(), context_quotes=()):
    from api.domain.preferences import COOKING_ALLOWED_ALIASES, redundant_cooking_policy
    from api.domain.preferences import PreferenceField as F
    oid = str(getattr(row, "observation_id", "unknown"))
    restrictions = []
    for reason in getattr(row, "hard_failure_reasons", ()):
        restrictions.append(RestrictionEvidence(condition="screening", outcome="conflict",
            field="screening", quote=str(getattr(reason, "code", reason)), reference=f"observation:{oid}:screening"))
    prefs = {p.field: p for p in state.values}
    cooking = prefs.get(F.COOKING_REQUIRED)
    policy = prefs.get(F.POLICY_COOKING)
    requires_cooking = bool(cooking and cooking.strength == "hard" and cooking.value is True) or bool(
        policy and not redundant_cooking_policy(state) and policy.strength == "hard"
        and str(policy.value).strip().casefold() in COOKING_ALLOWED_ALIASES)
    # Accepted source evidence survives compact dialogue windows. Contradictory
    # reports still yield unknown; never guess the occupant from the landlord.
    roommate = reported_roommate(reports, accepted=(*(p.evidence_text for p in state.values), *context_quotes))
    from api.domain.cooking_need import CookingMinimum, effective_cooking_minimum
    full_cooking = requires_cooking and effective_cooking_minimum(state) == CookingMinimum.NORMAL
    facts = getattr(row, "advisor_evidence", None)
    text = f"{getattr(row, 'title', '') or ''}\n{getattr(row, 'description', '') or ''}"
    multiple = bool(facts and (facts.multiple_addresses or facts.privacy_conflict)) or bool(re.search(
        r"另有|另外|also available|(?:普通房|common room).{0,60}(?:主人房|master room)|(?:主人房|master room).{0,60}(?:普通房|common room)", text, re.IGNORECASE))
    for field in ("title", "description"):
        source = getattr(row, field, None) or ""
        rules = []
        if requires_cooking:
            rules.append(("cooking", r"不(?:可以|能|可|准|允许)?(?:煮饭|做饭|煮)|禁止(?:煮饭|做饭)|无煮(?![饭食]?(?:限制|要求))[饭食]?|no cooking|cooking (?:is )?not allowed"))
        if full_cooking:
            rules.append(("cooking", r"(?:只能|只可|仅可|仅限|只限)(?:以)?\s*(?:小煮|煮面(?:汤)?(?:类)?|加热)|不能(?:煎炒炸|炒菜)|light cooking only|only light cooking"))
        if roommate == "female":
            rules.append(("roommate_occupant", r"(?:只(?:限|招|收|租)?|仅限|限|招|租给?)\s*(?:(?:\d+|[一二两三四五六七八九十]+)(?:个|位|名)?)?\s*男(?:学生|生|性|士)|\bmale(?: tenants?)? only\b"))
        elif roommate == "male":
            rules.append(("roommate_occupant", r"(?:只(?:限|招|收|租)?|仅限|限|招|租给?)\s*(?:(?:\d+|[一二两三四五六七八九十]+)(?:个|位|名)?)?\s*女(?:学生|生|性|士)|\bfemale(?: tenants?)? only\b"))
        occupants = prefs.get(F.HOUSEHOLD_OCCUPANTS)
        if occupants and occupants.value == 1:
            rules.append(("roommate_occupant", r"(?:只限|仅限|只招|限)(?:夫妇|夫妻|情侣)"))
        for condition, pattern in rules:
            for match in re.finditer(pattern, source, re.IGNORECASE):
                prefix = source[max(0, match.start()-8):match.start()]
                if re.search(r"不是|并非|取消|不再|并不|不是说|not\s+$|不$", prefix, re.IGNORECASE):
                    continue
                if condition == "cooking" and not full_cooking:
                    # A local parenthetical exception qualifies THIS prohibition;
                    # do not turn a different room's permission into this offer.
                    suffix = re.split(r"[。；;\n]", source[match.end():match.end()+80])[0]
                    if re.match(r"\s*[（(，,：:]*\s*(?:但|不过)?\s*(?:可以|可|允许|能)\s*小煮", suffix):
                        continue
                restrictions.append(RestrictionEvidence(condition=condition,
                    outcome="unknown" if multiple else "conflict", field=field,
                    quote=match.group(), span=match.span(), reference=f"observation:{oid}:{field}"))
    comparable = getattr(row, "monthly_rent_sgd", None)
    offers = tuple(RentalOfferEvidence(
        offer_id=f"{oid}:" + hashlib.sha256((o.text + repr(o.source_spans)).encode()).hexdigest()[:16],
        occupants=o.occupants, monthly_total=o.monthly_total, quote=o.text,
        source_spans=o.source_spans, period_basis=o.period_basis, period_context=o.period_context,
        accommodation_scope="unresolved_within_advertisement" if multiple else "single_room_advertisement")
        for o in getattr(facts, "advertised_offers", ()))
    fields = getattr(row, "advertised_price_fields", ())
    issues = []
    if fields and comparable is None:
        issues.append("normalized_amount_not_linked_to_requested_party_monthly_offer")
    if fields and re.search(r"(?:租金|价格|房租)\s*面议|rent negotiable|price on (?:request|application)", text, re.IGNORECASE):
        issues.append("normalized_amount_with_negotiable_source_price")
    if multiple:
        issues.append("multiple_offer_association_unresolved")
    for field in fields:
        party = {2} if field.field == "two_occupant_rent_sgd" else {None, 1}
        quoted = {o.monthly_total for o in offers if o.occupants in party and o.monthly_total is not None}
        if not multiple and quoted and field.amount not in quoted:
            issues.append("normalized_price_disagrees_with_same_scope_monthly_offer")
    return RentalDecision(listing_id=str(row.listing_id), observation_id=oid,
        automatic_route="excluded_known_conflict" if any(r.outcome == "conflict" for r in restrictions) else "eligible_for_measurement",
        restrictions=tuple(restrictions), advertised_fields=fields, offers=offers, price_issues=tuple(issues),
        comparable_monthly_total=comparable,
        price_status="conflict" if (facts and facts.monthly_status == "conflict") or "normalized_price_disagrees_with_same_scope_monthly_offer" in issues else "comparable" if comparable is not None else "party_or_period_unknown")
