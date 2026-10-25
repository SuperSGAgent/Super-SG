"""Bounded rental preview from executed evidence, never synthetic model prose."""
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from api.commute.answer_contracts import RoutePlan, TravelReference
from api.commute.comparison import compare_itineraries
from api.commute.display import display_minutes
from api.domain.conversation_agent import AgentStep
from api.domain.preference_identity import state_identity
from api.services.candidate_pool import route_ledger


def observed_preview(tools, *, listing_ids=None):
    identity = state_identity(tools.state)
    if tools.search_result is None or tools.search_identity != identity:
        return None
    ledger = route_ledger(tools)
    sources = {id(value): source for source, value in tools.observations.items()}
    chinese = any('\u3400' <= c <= '\u9fff' for c in tools.message)
    reply = ('已按现有条件查找，先给你本轮已核查通勤的广告线索：\n' if chinese else
             'I checked your current requirements. These are advertisement leads with measured reference travel:\n')
    ids, refs, plans, citations = [], [], [], []
    assumptions = []
    allowed = None if listing_ids is None else set(listing_ids)
    for row in tools.search_result.listings:
        if allowed is not None and row.listing_id not in allowed:
            continue
        key = str(row.listing_id)
        source = ledger.get(key)
        if (row.hard_failure_reasons or row.listing_id not in tools.observed_listing_ids
                or not source or not source.get('measured_reference_route')
                or source.get('measurement_scope') != 'reference_endpoints_not_property_doorstep'
                or source.get('reference_goal_comparison') == 'over_reference_goal'):
            continue
        binding = source.get('binding', {})
        catalog = getattr(getattr(tools.search_result, 'projection', None), 'catalog_revision', None)
        if (source.get('status') != 'succeeded' or not catalog
                or binding.get('task_id') != str(tools.task_id)
                or binding.get('listing_id') != key
                or binding.get('observation_id') != str(row.observation_id)
                or binding.get('catalog_revision') != catalog
                or binding.get('preference_revision') != tools.original.revision):
            continue
        handle = sources.get(id(source))
        route = source.get('route', {})
        try:
            expiry = datetime.fromisoformat(route.get('expires_at', ''))
            at = datetime.fromisoformat(route.get('travel_at', '')).astimezone(ZoneInfo('Asia/Singapore'))
        except (ValueError, TypeError):
            continue
        if expiry.tzinfo is None or expiry <= datetime.now(UTC) or not handle or handle not in tools.sources:
            continue
        summary = compare_itineraries(route.get('itineraries', []))
        if not summary['option_count']:
            continue
        origin = source.get('origin_reference', {}).get('label')
        destination = source.get('destination_reference', {}).get('label')
        mode = {'transit': '公共交通' if chinese else 'public transport',
                'walk': '步行' if chinese else 'walking'}.get(route.get('mode'))
        if not origin or not destination or not mode:
            continue
        value = summary['mean_minutes']
        shown = display_minutes(value)
        if shown <= 0:
            continue
        prefix = f'{len(ids)+1}. {row.address or "广告房源"}\n'
        span = (f'从{origin}到{destination}，{mode}大概{shown:g}分钟。' if chinese else
                f'From {origin} to {destination}, about {shown:g} minutes by {mode}.')
        start = len(reply) + len(prefix)
        reply += prefix + span + '\n'
        multiple = summary['option_count'] > 1
        refs.append(TravelReference(text=span, reply_start=start, reply_end=start+len(span),
            source=handle, kind='route_mean' if multiple else 'verified_measurement',
            minutes=value, itinerary_index=None if multiple else summary['options'][0]['itinerary_index']))
        plans.append(RoutePlan(source=handle, purpose='estimate'))
        ids.append(UUID(key));citations.append(handle)
        assumption = (f'按{at.month}月{at.day}日{at:%H:%M}出发估算。' if chinese else
                      f'Estimated for departure at {at:%Y-%m-%d %H:%M} Singapore time.')
        for item in (assumption, source.get('destination_assumption')):
            if item and item not in assumptions:
                assumptions.append(item)
        if len(ids) == 2:
            break
    if not ids:
        return None
    reply += '\n'.join(assumptions) + ('\n住处到起点、终点到实际目的地的接驳未计入，不保证实时班次。租金口径、租客限制与当前空房仍需逐套确认；这些只是部分线索，完整比较尚未完成。' if chinese else
        '\nAccess from the home to the reference origin and from the reference destination to the actual destination is not included; schedules are not guaranteed live. Price basis, tenant restrictions and current vacancy still need individual confirmation. This is a partial lead preview, not a completed comparison.')
    return AgentStep(action='answer', intent='preview', reply=reply, listing_ids=tuple(ids),
        citations=tuple(citations), travel_references=tuple(refs), route_plans=tuple(plans))
