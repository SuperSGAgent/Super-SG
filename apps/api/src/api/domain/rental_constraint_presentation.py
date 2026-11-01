"""Lossless presentation groups; never change the eligibility evidence ledger."""
from dataclasses import dataclass

from api.domain.rental_decision import RentalCondition, RentalDecision


@dataclass(frozen=True)
class ConstraintPresentation:
    topic: str
    outcome: str
    conditions: tuple[RentalCondition, ...]

    def quote(self, *, chinese: bool) -> str:
        quoted = [item.quote for item in self.conditions if item.quote]
        if not quoted:
            return ''
        return min(quoted, key=lambda value: (
            not any('\u3400' <= char <= '\u9fff' for char in value) if chinese else
            any('\u3400' <= char <= '\u9fff' for char in value), len(value)))


def constraint_presentations(decision: RentalDecision) -> tuple[ConstraintPresentation, ...]:
    """Group only equivalent typed predicates within one observation/offer.

    Keep the original objects (including spans, references and contradictory
    outcomes) in every group. Generic branches are aliases only when the exact
    evidence occurrence already has one unambiguous specific typed predicate.
    Multiple offer boundaries without an unambiguous span are never collapsed.
    """
    conditions = decision.conditions
    generic = {'roommate_occupant', 'screening', 'unclassified_condition'}
    field_topics = {'cooking_allowed': 'cooking', 'landlord_resident': 'landlord_resident',
        'private_bathroom': 'private_bathroom'}

    def topic_for(item: RentalCondition) -> str:
        if item.topic == 'cooking_allowed':
            return 'cooking'
        if item.topic == 'required_source_evidence':
            return field_topics.get(item.field, f'{item.topic}:{item.field}')
        if item.topic in generic:
            peers = {other.topic for other in conditions
                if other.topic not in generic and other.reference == item.reference
                and other.span == item.span and other.quote == item.quote
                and other.outcome == item.outcome and bool(item.quote)}
            if len(peers) == 1:
                return peers.pop()
        return item.topic

    def scope_for(item: RentalCondition, index: int) -> tuple:
        # References carry the observation identity; never merge foreign evidence.
        observation = item.reference.split(':', 2)[:2]
        if len(decision.offers) <= 1:
            return (*observation,)
        offers = []
        if item.field == 'description' and item.span is not None:
            for offer in decision.offers:
                if any(left <= item.span[0] and item.span[1] <= right
                       for left, right in offer.source_spans):
                    offers.append(offer.offer_id)
        return (*observation, offers[0]) if len(offers) == 1 else (*observation, 'unresolved', index)

    records = [(item, topic_for(item), scope_for(item, index))
        for index, item in enumerate(conditions)
        if item.outcome in {'conflict', 'needs_source', 'needs_user'}]
    grouped: dict[tuple, list[RentalCondition]] = {}
    for item, topic, scope in records:
        required = item.required_value
        if required is None:
            peers = {other.required_value for other, other_topic, other_scope in records
                if other_topic == topic and other_scope == scope and other.outcome == item.outcome
                and other.required_value is not None}
            if len(peers) == 1:
                required = peers.pop()
        # Unclassified evidence is not a semantic license to merge distinct rules.
        residual = (item.reference, item.span, item.quote) if topic in generic else ()
        key = (scope, topic, item.outcome, required, residual)
        grouped.setdefault(key, []).append(item)
    # A generic missing-field extraction is subordinate to a direct applicable
    # conflict for that exact observation/offer/policy. Keep its original proof
    # attached to the displayed conflict; do not rewrite the eligibility ledger.
    # Ambiguous offers, needs-user questions and distinct quoted uncertainties
    # cannot be erased by a different restriction elsewhere in the ad.
    for key in tuple(grouped):
        scope, topic, outcome, required, _ = key
        items = grouped[key]
        if outcome != 'needs_source' or any(item.quote for item in items):
            continue
        conflicts = [other for other, evidence in grouped.items()
            if other[0] == scope and other[1] == topic and other[2] == 'conflict'
            and (required is None or other[3] == required)
            and any(item.quote and item.span is not None
                and item.span[1] - item.span[0] == len(item.quote)
                and item.reference.startswith(f'observation:{decision.observation_id}:')
                for item in evidence)]
        if len(conflicts) == 1:
            grouped[conflicts[0]].extend(grouped.pop(key))
    return tuple(ConstraintPresentation(topic=key[1], outcome=key[2], conditions=tuple(items))
        for key, items in grouped.items())
