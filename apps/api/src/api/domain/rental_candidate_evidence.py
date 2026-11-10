"""Conservative read-time evidence; never changes source observations."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from api.domain.advertised_offers import (
    AdvertisedOffer,
    advertised_offers,
    short_rate_evidence,
)
from api.domain.listing_scope import SourceScope, source_scope
from api.domain.rental_offer_object import OfferObject, offered_object
from api.domain.room_offer import multiple_source_addresses, privacy_evidence


class SourceTagEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    quote: str
    field: str


class CandidateEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offer_object: OfferObject = Field(default_factory=OfferObject, exclude=True)
    source_tags: tuple[SourceTagEvidence, ...] = Field(default=(), exclude=True)
    monthly_status: Literal["verified", "unknown", "conflict"] = "unknown"
    privacy: Literal[
        "private_room", "shared_room", "bedspace", "whole_unit", "unknown"
    ] = "unknown"
    privacy_conflict: bool = Field(default=False, exclude=True)
    multiple_addresses: bool = Field(default=False, exclude=True)
    short_only: bool = False
    lease_months: tuple[int, ...] = ()
    flexible_lease: bool = False
    references: tuple[str, ...] = ()
    observed_at: AwareDatetime | None = None
    # Read-time diagnostic only. Existing persisted recommendation DTOs retain
    # their old shape; screening decisions and tool results carry the audit.
    source_scope: SourceScope = Field(default_factory=SourceScope, exclude=True)
    advertised_offers: tuple[AdvertisedOffer, ...] = Field(default=(), exclude=True)


def months(text: str) -> tuple[int, ...]:
    result = []
    for word, value in (
        ("一年", 12),
        ("两年", 24),
        ("二年", 24),
        ("半年", 6),
        ("one year", 12),
        ("two years", 24),
        ("six months", 6),
    ):
        if word in text.lower():
            result.append(value)
    result.extend(
        int(m)
        for m in re.findall(
            r"(?<!\d)(\d{1,2})\s*(?:个月|個月|months?\b)", text, re.IGNORECASE
        )
    )
    return tuple(sorted(set(result)))


def inspect_candidate(
    *,
    title: str | None,
    description: str | None,
    listing_type: str,
    metadata: dict,
    lease_term: str | None = None,
) -> CandidateEvidence:
    text = f"{title or ''}。{description or ''}"
    # Remove only the negated offer phrase, not its affirmative neighbours.
    # In particular, “没有床位/没有搭房” is evidence against a shared offer.
    positive_text = re.sub(
        r"(?:没有|不提供|非|不是|不出租|不接受|不支持)\s*(?:任何)?\s*(?:床位|搭房|共用卧室)|"
        r"\b(?:no|not(?: a| an)?|without)\s+(?:bed\s*spaces?|bedspaces?|shared bedrooms?|sharing(?: (?:a )?room)?)\b",
        " ", text, flags=re.IGNORECASE)
    # Drop explicit negated clauses before positive evidence extraction, rather than
    # treating 'not a bedspace' or 'not short-term' as positive classifications.
    clauses = [x.strip() for x in re.split(r"[，,。；;！!\n]", positive_text)]
    positive = "；".join(
        x
        for x in clauses
        if not re.search(
            r"不是|不提供|不出租|不接受|非床位|不支持|\bnot\b|\bno\b", x, re.IGNORECASE
        )
    )
    source = metadata.get("source_details") or {}
    labeled = source.get("labeled_fields") or {}
    price = str(labeled.get("价格") or "")
    rent = (
        metadata.get("raw_fields", {}).get("monthly_rent_sgd")
        if isinstance(metadata.get("raw_fields"), dict)
        else None
    )
    monthly = bool(
        re.search(
            r"月租|每月|一个月|/月|monthly|per month|/mo\b|\bpcm\b",
            positive + " " + price,
            re.IGNORECASE,
        )
    )
    short_price = short_rate_evidence(positive + " " + price)
    # Only explicit raw user/source units count; normalization's assigned monthly
    # period alone is not independent proof for legacy portal observations.
    if isinstance(rent, dict) and rent.get("period") in {"month", "monthly", "pcm"}:
        monthly = True
    offers = advertised_offers(text, multiple_addresses=multiple_source_addresses(text))
    monthly = monthly or any(o.monthly_total is not None for o in offers)
    scope = source_scope(metadata)
    effective_type = scope.value if scope.value in {"room", "whole_unit"} else listing_type
    privacy, privacy_conflict = privacy_evidence(positive, metadata, effective_type)
    offer_object = offered_object(title, description)
    if offer_object.kind in {'bedspace', 'shared_room'}:
        privacy = offer_object.kind
        privacy_conflict = False
    flexible = bool(
        re.search(
            r"长短租均可|长短租都可|不限长短租|long.{0,8}short.{0,8}(?:welcome|available)|flexible lease",
            text,
            re.IGNORECASE,
        )
    )
    short_only = not flexible and bool(
        re.search(
            r"仅(?:限)?短租|只(?:限|做|接受)?短租|只租.{0,4}(?:天|周)|short[- ]term only",
            positive,
            re.IGNORECASE,
        )
    )
    lease_text = "；".join(
        c
        for c in clauses
        if not re.search(r"不租|不接受|不是|不支持|\bnot\b", c, re.IGNORECASE)
    )
    lease_values = months(lease_term or "") or (
        months(lease_text)
        if re.search(
            r"租期|租约|可租|租一年|年租|lease|tenancy", lease_text, re.IGNORECASE
        )
        else ()
    )
    # Bounds/alternatives are not silently interpreted as an exact lease.
    if (
        re.search(
            r"至少|起租|最多|minimum|maximum|\d\s*[-~至到]\s*\d",
            lease_text,
            re.IGNORECASE,
        )
        and not lease_term
    ):
        lease_values = ()
    refs = (
        "observation.title",
        "observation.description",
        "observation.normalization_metadata.source_details",
    )
    return CandidateEvidence(
        offer_object=offer_object,
        source_tags=tuple(SourceTagEvidence(quote=tag,
            field=f"normalization_metadata.source_details.tags.{index}")
            for index, tag in enumerate(source.get("tags") or ())
            if isinstance(tag, str) and tag.strip()),
        monthly_status="conflict"
        if short_price or multiple_source_addresses(text)
        else "verified"
        if monthly
        else "unknown",
        privacy=privacy,
        privacy_conflict=privacy_conflict,
        multiple_addresses=multiple_source_addresses(text),
        short_only=short_only,
        lease_months=lease_values,
        flexible_lease=flexible,
        references=refs,
        source_scope=scope,
        advertised_offers=offers,
    )
