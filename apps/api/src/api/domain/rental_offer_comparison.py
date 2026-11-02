"""Read-only comparison facts from an already current room/party assessment.

An advertisement's alternative occupancy price is not tenant eligibility. This
projection neither assesses a candidate nor chooses a different room or party.
"""
from dataclasses import dataclass
from decimal import Decimal

from api.domain.advertised_offers import advertised_offers
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState
from api.domain.rental_claim_projection import AdvertisedTerm
from api.domain.rental_decision import RentalDecision, assessment_is_current
from api.domain.rental_price_evidence import compatible_monthly_price_proofs


@dataclass(frozen=True)
class OfferComparisonView:
    listing_id: str
    observation_id: str
    occupants: int
    monthly_amount: Decimal
    room: str | None
    alternative_party_terms: tuple[AdvertisedTerm, ...]
    single_only_terms: tuple[AdvertisedTerm, ...]


def _literal_term(row, *, field, span, quote, topic, scope='selected_room'):
    raw = getattr(row, field, None) if field in {'title', 'description'} else None
    if (not isinstance(raw, str) or not span or len(span) != 2
            or not 0 <= span[0] < span[1] <= len(raw)
            or raw[slice(*span)] != quote):
        return None
    return AdvertisedTerm(topic, quote, field,
        f'observation:{row.observation_id}:{field}', tuple(span), scope)


def offer_comparison_view(row, decision, state):
    """Never upgrade an old/foreign decision or infer a missing party limit."""
    if (not isinstance(state, PreferenceState) or not isinstance(decision, RentalDecision)
            or not getattr(row, 'listing_id', None) or not getattr(row, 'observation_id', None)
            or not assessment_is_current(decision, row, state)):
        return None
    if (decision.assessment_context.scope != 'personal' or decision.eligibility == 'excluded'
            or not decision.assessment_context.owner_id or not decision.assessment_context.task_id):
        return None
    price = decision.qualified_monthly_price
    party = next((v.value for v in state.values if v.field == F.HOUSEHOLD_OCCUPANTS), None)
    if (price is None or type(party) is not int or party != price.occupants
            or price.period != 'month' or price.currency != 'SGD'
            or decision.price_status != 'comparable'
            or price.amount != decision.comparable_monthly_total):
        return None
    # Current canonical price authority must also have a literal same-room
    # proof. Canonical-owner publications need their separate existing reader.
    proofs = compatible_monthly_price_proofs(row, occupants=party, amount=price.amount)
    if not proofs or {p.room for p in proofs} != {price.room}:
        return None
    evidence = getattr(row, 'advisor_evidence', None)
    if evidence is not None and (evidence.multiple_addresses or evidence.privacy_conflict):
        return None
    alternatives = []
    for offer in decision.offers:
        if (offer.accommodation_scope != 'single_room_advertisement'
                or not offer.offer_id.startswith(str(row.observation_id) + ':')
                or offer.occupants not in {1, 2} or offer.occupants == party
                or offer.monthly_total is None):
            continue
        if len({o.monthly_total for o in decision.offers
                if o.occupants == offer.occupants
                and o.accommodation_scope == 'single_room_advertisement'}) != 1:
            continue
        alternate = compatible_monthly_price_proofs(row,
            occupants=offer.occupants, amount=offer.monthly_total)
        for proof in alternate:
            if (proof.room != price.room or proof.occupants != offer.occupants
                    or proof.period_basis != 'explicit_month' or len(proof.source_spans) != 1):
                continue
            for source in proof.source_spans:
                term = _literal_term(row, field=source.field,
                    span=(source.start, source.end), quote=source.quote, topic='party_monthly_price')
                if term is not None:
                    alternatives.append(term)
    single = []
    for condition in decision.conditions:
        if (condition.topic != 'occupants' or condition.user_field != F.HOUSEHOLD_OCCUPANTS
                or condition.outcome != 'pass' or getattr(row, 'max_occupants', None) != 1
                or condition.reference != f'observation:{row.observation_id}:{condition.field}'
                or any(o.occupants is not None and o.occupants > 1 for o in decision.offers)):
            continue
        # Only an explicit source limit, not the absence of another quote or
        # an advertised normalized max_occupants convenience field.
        if not any(o.occupant_limit == 1 for o in advertised_offers(condition.quote)):
            continue
        term = _literal_term(row, field=condition.field, span=condition.span,
            quote=condition.quote, topic='occupants', scope='unresolved_offer')
        if term is not None:
            single.append(term)
    return OfferComparisonView(str(row.listing_id), str(row.observation_id), party,
        price.amount, price.room, tuple(dict.fromkeys(alternatives)), tuple(dict.fromkeys(single)))
