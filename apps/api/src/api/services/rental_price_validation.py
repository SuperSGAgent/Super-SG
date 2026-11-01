"""Ground advertised monthly-price prose in the current cited room offer.

No new model evidence schema: unclear prose/source association is bounded review
feedback, not permission to borrow a number or period from another advertisement.
"""
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField
from api.domain.rental_price_evidence import (
    ROOMS,
    monthly_claims,
    party_scope,
    room_scope,
    source_proofs,
)
from api.services.rental_source_scope import aliases, claim_listing_scopes

__all__ = ["ROOMS", "monthly_claims", "party_scope", "room_scope", "source_proofs", "validate_advertised_monthly_prices"]

def _error(claim, reason):
    raise ValueError(f'ANSWER.MONTHLY_PRICE_NOT_SOURCE_GROUNDED: {claim.amount}/month {reason}; '
        'quote only the exact cited room offer, or retain the bare advertised amount and state its period is unconfirmed')


def validate_advertised_monthly_prices(answer, tools):
    from api.services.rental_advice_delivery import is_canonical_source_advice
    from api.services.rental_completion_delivery import is_canonical_completion_evidence
    from api.services.rental_owned_comparison import is_canonical_owned_comparison
    from api.services.rental_source_browse import is_canonical_source_browse
    from api.services.rental_source_consultation import is_canonical_source_consultation
    from api.services.rental_source_verification import is_source_verification_answer
    if (is_canonical_source_browse(answer, tools) or is_canonical_source_consultation(answer, tools)
            or is_canonical_source_advice(answer, tools) or is_canonical_owned_comparison(answer, tools) or is_canonical_completion_evidence(answer, tools)
            or is_source_verification_answer(answer, tools)):
        return  # Exact backend raw quotation only; never arbitrary quoted prose.
    result = getattr(tools, 'search_result', None)
    source_names = tuple(name for row in getattr(result, 'listings', ()) for name in aliases(row))
    purpose = getattr(getattr(tools, 'task_state', None), 'purpose', None)
    goals = getattr(purpose, 'goals', ())
    factual_examples = (getattr(tools, 'task_protocol', None) == 'rental-task-context-v2' and bool(goals)
        and all(goal.kind == 'factual' for goal in goals)
        and not answer.listing_ids and not answer.citations)
    accepted_budget = next((item.value for item in tools.state.values
        if item.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD), None)
    claims = monthly_claims(answer.reply, source_names=source_names,
        answer_cost_basis=True, factual_examples=factual_examples, accepted_budget=accepted_budget)
    if not claims:
        return
    if result is None or tools.search_identity != state_identity(tools.state):
        _error(claims[0], 'has no current cited listing source')
    cited = set().union(*(tools.source_listing_ids.get(c, set()) for c in answer.citations))
    if answer.listing_ids:
        cited &= set(answer.listing_ids)
    cited &= tools.observed_listing_ids
    rows = [row for row in result.listings if row.listing_id in cited]
    if not rows:
        _error(claims[0], 'has no owned observed listing citation')
    proofs = {row.listing_id: tuple(source_proofs(row)) for row in rows}
    for claim, candidates, invalid_ordinal in claim_listing_scopes(answer, rows, claims):
        if invalid_ordinal:
            _error(claim, 'has an unbound numbered listing section')
        if len(candidates) != 1:
            _error(claim, 'has ambiguous listing scope')
        room, party = room_scope(answer.reply, claim.number_start), party_scope(answer.reply, claim.number_start, claim.end)
        supports = proofs[next(iter(candidates))]
        if not any(amount == claim.amount and (room is None or source_room == room)
                   and (party is None or source_party == party)
                   for amount, source_room, source_party in supports):
            _error(claim, 'is not a coherent monthly amount for that room/party')
