"""Ground advertised monthly-price prose in the current cited room offer.

No new model evidence schema: unclear prose/source association is bounded review
feedback, not permission to borrow a number or period from another advertisement.
"""
import re
from decimal import Decimal

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField
from api.domain.rental_price_evidence import (
    BREAK,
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


def _factual_budget_read_view(reply, accepted_budget):
    """Mask only closed nonnumeric source disclaimers, preserving offsets.

    This answer-only view never changes source text, evidence or permissions.
    Unknown tails, named sources and affirmative offer clauses stay visible.
    """
    if accepted_budget is not None:
        for claim in monthly_claims(reply):
            if (claim.amount != Decimal(str(accepted_budget))
                    and re.match(r'\s*(?:新币|新元|元|SGD)?\s*的?\s*'
                        r'(?:预算|上限)(?:仍|保持)?(?:不变|未改|没有改变)', reply[claim.end:])):
                _error(claim, 'does not match the saved budget it claims is unchanged')
    characters = list(reply)
    left = 0
    for boundary in (*BREAK.finditer(reply), None):
        right = boundary.start() if boundary else len(reply)
        clause = reply[left:right]
        denied_label = re.fullmatch(r'\s*(?:并非|并不是|不是)\s*'
            r'(?:广告|房源)(?:报价|价格|实际报价)\s*', clause)
        no_read = re.fullmatch(r'\s*(?:也\s*)?(?:(?:这次|本轮|这一轮)\s*)?(?:我\s*)?'
            r'(?:不|不会|不要|不再)\s*(?:为此|为这个假设|为这一假设)?\s*'
            r'(?:(?:重新|再次|新)\s*)?(?:查|搜索|查询|检索|读取)\s*'
            r'(?:新的?\s*)?(?:广告|房源)\s*', clause)
        if denied_label or no_read:
            characters[left:right] = ' ' * (right - left)
        left = boundary.end() if boundary else len(reply)
    return ''.join(characters)


def validate_advertised_monthly_prices(answer, tools, *, factual_component=False):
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
    from api.services.rental_task_lifecycle import effect_policy
    factual_examples = (getattr(tools, 'task_protocol', None) == 'rental-task-context-v2'
        and (factual_component or effect_policy(tools).communication_only)
        and not answer.listing_ids and not answer.citations)
    accepted_budget = next((item.value for item in tools.state.values
        if item.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD), None)
    reply_view = (_factual_budget_read_view(answer.reply, accepted_budget)
        if factual_examples else answer.reply)
    component = getattr(tools, '_task_factual_component', None)
    if (not factual_component and component is not None
            and answer.reply.endswith('\n\n' + component.reply)):
        # Validate the independent paragraph in its own factual scope, then
        # preserve offsets while checking every remaining housing claim. A
        # hypothetical cost must not acquire the sibling's advertisement scope.
        from api.services.rental_presentation import validate_factual_component_scope
        validate_factual_component_scope(component, tools)
        validate_advertised_monthly_prices(component, tools, factual_component=True)
        reply_view = reply_view[:-len(component.reply)] + ' ' * len(component.reply)
    claims = monthly_claims(reply_view, source_names=source_names,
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
