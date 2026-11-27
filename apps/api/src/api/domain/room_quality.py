"""Read-only room comfort evidence. Never a need editor or price-as-quality proxy."""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

POLICY = "room-value-v1"


class RoomFeature(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    feature: Literal["private_bathroom", "window", "room_area_sqm"]
    value: bool | Decimal
    field: str
    quote: str
    span: tuple[int, int] | None = None
    observation_id: str


class RoomQuality(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    policy: str = POLICY
    features: tuple[RoomFeature, ...] = ()
    scope: str = "advertised_single_room_not_current_confirmation"
    instruction: str = (
        "An explicit hard budget is a ceiling; an approximate target permits evidenced tradeoffs. Compare "
        "comfort upgrades and economical alternatives. Unknown is not absent; do not "
        "infer room area from unit area, en-suite from master-room labels, or quality "
        "from higher price. Existing user priorities and hard conditions win."
    )


class RoomSourceClaim(BaseModel):
    """Literal explanatory quote, deliberately not a ranked room feature."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    field: Literal["title", "description"]
    quote: str
    span: tuple[int, int]
    interpretation: Literal["bed_size_not_room_area", "bathroom_location_exclusivity_unknown"]


def room_source_claims(row) -> tuple[RoomSourceClaim, ...]:
    claims = []
    for field in ("title", "description"):
        source = getattr(row, field, None) or ""
        for interpretation, pattern in (
            ("bed_size_not_room_area", r"\b(?:Queen|King)[ -]*(?:size[ -]*)?(?:大床|床|bed\b)"),
            ("bathroom_location_exclusivity_unknown", r"独立(?:一间|一個|一个)?(?:浴室|卫生间|厕所)"),
        ):
            match = re.search(pattern, source, re.IGNORECASE)
            if match is None:
                continue
            prefix = source[max(0, match.start()-12):match.start()]
            if re.search(r"无|没|不带|没有|\bno\s+|\bnot\s+|\bwithout\s+", prefix, re.IGNORECASE):
                continue
            claims.append(RoomSourceClaim(field=field, quote=match.group(), span=match.span(),
                interpretation=interpretation))
    return tuple(claims)


def room_quality(row) -> RoomQuality:
    evidence = getattr(row, "advisor_evidence", None)
    if (not evidence or evidence.multiple_addresses or evidence.privacy_conflict
            or evidence.privacy != "private_room"):
        return RoomQuality()
    offers = {(o.monthly_total, o.occupants) for o in evidence.advertised_offers
              if o.monthly_total is not None}
    # A feature must belong to this room, not another room in the same advert.
    text = f"{row.title or ''}\n{row.description or ''}"
    if len(offers) > 1 or re.search(
        r"另有|另外|还有|also available|(?:普通房|common room).{0,60}(?:主人房|master room)|"
        r"(?:主人房|master room).{0,60}(?:普通房|common room)", text, re.IGNORECASE
    ):
        return RoomQuality()
    features = []
    for feature, positive, negative in (
        ("private_bathroom", r"独立(?:卫生间|卫浴|浴室)|独卫|attached bathroom|en[ -]?suite|private bathroom",
         r"无(?:独卫|独立卫生间|独立卫浴)|没有(?:独卫|独立卫生间|独立卫浴)|共用(?:卫生间|卫浴|浴室)|shared bathroom|no (?:private|attached) bathroom|not en[ -]?suite"),
        ("window", r"有窗(?:户)?|带窗|with (?:a )?window|has (?:a )?window",
         r"无窗|没(?:有)?窗|无(?:对外)?窗|windowless|no windows?|without (?:a )?window"),
    ):
        matches = []
        for field in ("title", "description"):
            source = getattr(row, field) or ""
            for polarity, pattern in ((True, positive), (False, negative)):
                for match in re.finditer(pattern, source, re.IGNORECASE):
                    # Drop a positive substring inside a longer negative phrase.
                    if polarity and any(m.start() <= match.start() and m.end() >= match.end()
                                        for m in re.finditer(negative, source, re.IGNORECASE)):
                        continue
                    prefix = source[max(0, match.start()-5):match.start()]
                    if polarity and re.search(r"无|没|不带|没有|\bno\s|not\s", prefix, re.IGNORECASE):
                        continue
                    clause = re.split(r"[，,。；;\n]", source[:match.start()])[-1]
                    # Shared-space facilities and future wishes are not room facts.
                    if re.search(r"客厅|厨房|走廊|楼道|阳台|living room|kitchen|corridor|balcony|希望|可加装|计划|if you want", clause, re.IGNORECASE):
                        continue
                    if not polarity and re.search(r"不是|并非|not\s", prefix, re.IGNORECASE):
                        continue
                    matches.append(RoomFeature(feature=feature, value=polarity, field=field,
                        quote=match.group(), span=match.span(), observation_id=str(row.observation_id)))
        if len({m.value for m in matches}) == 1:
            features.append(matches[0])
        elif not matches and feature == "private_bathroom" and row.private_bathroom is not None:
            features.append(RoomFeature(feature=feature, value=row.private_bathroom,
                field="private_bathroom", quote="normalized_advertisement_field",
                observation_id=str(row.observation_id)))
    areas = []
    for field in ("title", "description"):
        for match in re.finditer(r"(?:房间面积|房間面積|room area)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:平方米|平米|m²|sqm)(?![a-z])", getattr(row, field) or "", re.IGNORECASE):
            area = Decimal(match.group(1))
            if 0 < area <= 100:
                areas.append(RoomFeature(feature="room_area_sqm", value=area, field=field,
                    quote=match.group(), span=match.span(), observation_id=str(row.observation_id)))
    if len({a.value for a in areas}) == 1:
        features.append(areas[0])
    return RoomQuality(features=tuple(features))


def comfort_key(row, *, state=None):
    from api.domain.budget_value import ignored_value_features
    ignored = ignored_value_features(state) if state is not None else frozenset()
    features = {f.feature: f.value for f in room_quality(row).features if f.feature not in ignored}
    # Positive evidence only; unknown is never described as a failed amenity.
    return (-sum(v is True for v in features.values()),
            -int(features.get("private_bathroom") is True),
            -features.get("room_area_sqm", Decimal(0)))


def comparable_monthly(row):
    evidence = getattr(row, "advisor_evidence", None)
    return (row.monthly_rent_sgd if evidence and evidence.monthly_status == "verified"
            and not row.hard_failure_reasons else None)


def recorded_budget_risk(row, state):
    """Soft exploration caution, never a verified price or hard exclusion.

    Unknown-period advertisements remain unknown, but a recorded amount above
    the budget should not outrank an otherwise similar nearby lead whose amount
    is below it. No reward for spending up to the cap or for the lowest amount.
    """
    from api.domain.preferences import PreferenceField as F
    values = {v.field: v.value for v in state.values}
    cap = values.get(F.TWO_OCCUPANT_BUDGET) if values.get(F.HOUSEHOLD_OCCUPANTS) == 2 else None
    cap = cap or values.get(F.BUDGET_MAX_MONTHLY_SGD) or values.get(F.BUDGET_TARGET_MONTHLY_SGD)
    if cap is None:
        return False
    fields = getattr(row, "advertised_price_fields", ())
    party_fields = [f for f in fields if f.field == "two_occupant_rent_sgd"] if values.get(F.HOUSEHOLD_OCCUPANTS) == 2 else []
    amounts = [f.amount for f in (party_fields or fields) if f.status == "PRESENT"]
    return bool(amounts) and min(amounts) > Decimal(str(cap))


def value_key(row, *, economy=False, state=None):
    evidence = getattr(row, "advisor_evidence", None)
    if evidence is None or evidence.privacy != "private_room":
        return (False, 0, 0, Decimal(0), Decimal(0))
    price = comparable_monthly(row)
    # An unknown-period amount cannot outrank a qualified comparable upgrade.
    priced = (price is None, price if price is not None else Decimal(0))
    comfort = comfort_key(row, state=state)
    return (*priced, *comfort) if economy else (price is None, *comfort, priced[1])


def requested_comparison_features(state):
    """Accepted typed preference dimensions; never extract needs from prose."""
    from api.domain.preference_evidence_contract import window_requirement
    from api.domain.preferences import PreferenceField as F
    values = {preference.field: preference.value for preference in state.values} if state is not None else {}
    requested = []
    if values.get(F.PRIVATE_BATHROOM_REQUIRED) is True:
        requested.append('private_bathroom')
    if F.AMENITIES in values and window_requirement(values[F.AMENITIES]):
        requested.append('window')
    return tuple(requested)


def published_room_quality(row, *, decision=None):
    """Comfort claims share source-disposition fences; ranking stays raw."""
    from api.domain.rental_claim_projection import project_rental_claims
    quality = room_quality(row)
    if (not getattr(row, "listing_id", None) or decision is not None and (
            str(decision.listing_id) != str(row.listing_id)
            or str(decision.observation_id) != str(row.observation_id))):
        return quality.model_copy(update={"features": ()})
    material = project_rental_claims(row, decision)
    return quality.model_copy(update={'features': tuple(f for f in quality.features
        if material.feature_publication_status(f.feature,
            'absent' if f.value is False else 'present', evidence=(f,))
            in {'present', 'absent'})})
