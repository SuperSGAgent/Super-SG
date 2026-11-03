"""Deliver already checked selected-reference travel; no new execution or needs."""
import re

from api.commute.answer_contracts import RoutePlan
from api.commute.answer_validation import validate_travel_answer
from api.domain.conversation_language import chinese_response
from api.domain.preference_identity import state_identity
from api.domain.rental_followthrough import (
    rental_search_control,
    source_consultation_requested,
)
from api.services.rental_completion import DESTINATIONS, readiness
from api.services.rental_evidence_preview import reference_summaries
from api.services.route_comparison_evidence import same_reference_measurement


def deliver_reference_commutes(answer, tools, *, search_paused=False):
    """Append missing measured evidence only to active personalized selections.

    Existing claims are validated first, never replaced or made true by adding
    a correct sentence. Rebinding the answer is idempotent, including equivalent
    listing ledgers for one observed station query.
    """
    if (not answer.listing_ids or search_paused or rental_search_control(tools.message) == 'pause'
            or getattr(tools, 'search_is_partial', False)
            or source_consultation_requested(tools.message)
            or re.search(r'假设|如果|比如|例如|\b(?:if|suppose|hypothetical|example)\b', tools.message, re.IGNORECASE)
            or not getattr(tools, 'search_request', None)):
        return answer
    policy = readiness(tools)
    if (not policy.ready or policy.explicit_browsing
            or not any(v.field in DESTINATIONS for v in tools.state.values)
            or not tools.search_request.destination_anchors):
        return answer
    measurements = list(reference_summaries(tools, listing_ids=answer.listing_ids, include_over_goal=True))
    if not measurements:
        return answer
    values = {v.field.value: v.value for v in tools.state.values}
    referenced = {ref.source for ref in (*answer.travel_references, *answer.itinerary_references)}
    # An empty estimate plan is metadata, not an existing numeric assertion.
    # Let the exact missing measurement fill it; other invalid plans/claims
    # retain normal rejection rather than being rewritten.
    from api.services.rental_source_quotation import (
        carry_source_quotations,
        source_quotation_spans,
    )
    validation_view = carry_source_quotations(answer,
        answer.model_copy(update={'route_plans': tuple(plan for plan in answer.route_plans
            if plan.source in referenced or plan.purpose != 'estimate')}), tools)
    validate_travel_answer(validation_view, tools, accepted_goal=values.get('commute.max_minutes'),
        identity=state_identity(tools.state), source_quote_spans=source_quotation_spans(validation_view, tools))
    reply = answer.reply
    refs, plans, citations = list(answer.travel_references), list(answer.route_plans), list(answer.citations)
    chinese = chinese_response(tools)
    for measured in measurements:
        conveyed = next((ref for ref in refs if ref.kind != 'user_goal' and ref.metric == 'total'
            and (ref.source == measured.source or same_reference_measurement(
                tools.observations.get(ref.source, {}), measured.observation))), None)
        if conveyed:
            # Equivalent endpoints/time/itineraries may serve several listings.
            # Admission above independently checked each selected ledger.
            # One exact common station query needs no duplicate displayed text.
            if measured.scope_disclosure and measured.scope_disclosure not in reply:
                reply += '\n' + measured.scope_disclosure
                citations.append(measured.source)
            continue
        label = (getattr(measured.row, 'address', None) or
                 ('这条房源' if chinese else 'This listing'))[:120]
        prefix = f'\n{label}：' if chinese else f'\n{label}: '
        start = len(reply) + len(prefix)
        reply += prefix + measured.text + ' '.join(measured.annotations)
        reply += ('住处到起点、终点到实际目的地的接驳未计入，不保证实时班次。' if chinese else
            ' Access from the home to the reference origin and from the reference destination to the actual destination is not included; schedules are not guaranteed live.')
        refs.append(measured.reference(start))
        citations.append(measured.source)
        if not any(plan.source == measured.source or same_reference_measurement(
                tools.observations.get(plan.source, {}), measured.observation) for plan in plans):
            plans.append(RoutePlan(source=measured.source, purpose='estimate'))
    if len(plans) > 3:
        raise ValueError('ANSWER.TOO_MANY_ROUTE_PLANS')
    # Revalidate typed output limits; never use unvalidated model_copy to exceed
    # the existing reply/ref/source bounds when a model selects up to eight IDs.
    delivered = type(answer).model_validate(answer.model_dump() | {'reply': reply,
        'travel_references': tuple(refs), 'route_plans': tuple(plans),
        'citations': tuple(dict.fromkeys(citations))})
    return carry_source_quotations(answer, delivered, tools)
