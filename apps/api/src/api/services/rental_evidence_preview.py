"""Bounded rental preview from executed evidence, never synthetic model prose."""
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from api.commute.answer_contracts import RoutePlan, TravelReference
from api.commute.comparison import compare_itineraries
from api.commute.display import display_minutes
from api.domain.conversation_agent import AgentStep
from api.domain.conversation_language import chinese_response
from api.domain.preference_identity import state_identity
from api.services.candidate_pool import route_ledger


@dataclass(frozen=True)
class ReferenceSummary:
    row: object
    observation: dict
    source: str
    text: str
    minutes: float
    kind: str
    itinerary_index: int | None
    departure: str
    scope_disclosure: str | None = None

    @property
    def annotations(self):
        return tuple(value for value in (self.departure,
            self.observation.get('destination_assumption'), self.scope_disclosure) if value)

    def reference(self, start):
        return TravelReference(text=self.text, reply_start=start,
            reply_end=start+len(self.text), source=self.source, kind=self.kind,
            minutes=self.minutes, itinerary_index=self.itinerary_index)


def reference_summaries(tools, *, listing_ids=None, include_over_goal=False, explain_over_limit=False,
        factual_only=False):
    """Yield current owned measurements; factual_only never grants selection admission.

    Measurement proof is independent of personal eligibility. Only the bounded
    no-selection completion renderer requests facts for source-pending rows.
    """
    identity = state_identity(tools.state)
    if tools.search_result is None or tools.search_identity != identity:
        return
    ledger = route_ledger(tools)
    sources = {id(value): source for source, value in tools.observations.items()}
    chinese = chinese_response(tools)
    allowed = None if listing_ids is None else set(listing_ids)
    for row in tools.search_result.listings:
        from api.services.rental_progressive_gate import personalized_allowed
        if not personalized_allowed(row, tools) and not (explain_over_limit or factual_only):
            continue
        if allowed is not None and row.listing_id not in allowed:
            continue
        key = str(row.listing_id)
        source = ledger.get(key)
        if ((row.hard_failure_reasons and not (explain_over_limit or factual_only)) or row.listing_id not in tools.observed_listing_ids
                or not source or not source.get('measured_reference_route')
                or source.get('measurement_scope') != 'reference_endpoints_not_property_doorstep'
                or (not include_over_goal and source.get('reference_goal_comparison') == 'over_reference_goal')):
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
            at = datetime.fromisoformat(route.get('travel_at', ''))
            if at.tzinfo is None:
                continue
            at = at.astimezone(ZoneInfo('Asia/Singapore'))
        except (ValueError, TypeError):
            continue
        if (expiry.tzinfo is None or at.tzinfo is None or expiry <= datetime.now(UTC)
                or not handle or handle not in tools.sources
                or row.listing_id not in tools.source_listing_ids.get(handle, set())
                or source.get('context_identity', identity) != identity
                or route.get('stale')
                or getattr(row, 'is_active', True) is False
                or getattr(row, 'is_latest_observation', True) is False):
            continue
        from api.commute.providers import OneMapRouteProvider
        if (route.get('provider') == OneMapRouteProvider.name
                and route.get('provider_version') != OneMapRouteProvider.version):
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
        if explain_over_limit:
            hard_goal = next((p.value for p in tools.state.values
                if p.field.value == 'commute.max_minutes' and p.strength == 'hard'), None)
            if hard_goal is None or value <= float(hard_goal):
                continue  # Factual rejection only, never an eligibility bypass.
        shown = display_minutes(value)
        if shown <= 0:
            continue
        multiple = summary['option_count'] > 1
        span = (f'从{origin}到{destination}，{mode}大概{shown:g}分钟。' if chinese else
                f'From {origin} to {destination}, about {shown:g} minutes by {mode}.')
        others = source.get('other_origin_references_not_compared')
        incomplete = isinstance(others, (list, tuple)) and any(isinstance(value, str) and value.strip() for value in others)
        disclosure = ((f'以{origin}为已测起点；同一广告的其他参考点尚未逐一比较。排序仅依据已测参考点，不能认定最快起点。'
            if chinese else f'The measured origin is {origin}; other advertised reference points remain unexamined. Ranking uses measured references only and does not establish the fastest origin.')
            if incomplete else None)
        yield ReferenceSummary(row, source, handle, span, value,
            'route_mean' if multiple else 'verified_measurement',
            None if multiple else summary['options'][0]['itinerary_index'],
            (f'按{at.month}月{at.day}日{at:%H:%M}出发估算。' if chinese else
             f'Estimated for departure at {at:%Y-%m-%d %H:%M} Singapore time.'), disclosure)


def observed_preview(tools, *, listing_ids=None):
    chinese = chinese_response(tools)
    reply = ('已按现有条件查找，先给你本轮已核查通勤的广告线索：\n' if chinese else
             'I checked your current requirements. These are advertisement leads with measured reference travel:\n')
    ids, refs, plans, citations = [], [], [], []
    assumptions = []
    for measured in reference_summaries(tools, listing_ids=listing_ids):
        prefix = f'{len(ids)+1}. {measured.row.address or "广告房源"}\n'
        start = len(reply) + len(prefix)
        reply += prefix + measured.text + '\n'
        refs.append(measured.reference(start))
        plans.append(RoutePlan(source=measured.source, purpose='estimate'))
        ids.append(UUID(str(measured.row.listing_id)));citations.append(measured.source)
        for item in measured.annotations:
            if item and item not in assumptions:
                assumptions.append(item)
        from api.domain.rental_selection import selection_limit
        if len(ids) == min(2, selection_limit(tools.message)):
            break
    if not ids:
        return None
    reply += '\n'.join(assumptions) + ('\n住处到起点、终点到实际目的地的接驳未计入，不保证实时班次。租金口径、租客限制与当前空房仍需逐套确认；这些只是部分线索，完整比较尚未完成。' if chinese else
        '\nAccess from the home to the reference origin and from the reference destination to the actual destination is not included; schedules are not guaranteed live. Price basis, tenant restrictions and current vacancy still need individual confirmation. This is a partial lead preview, not a completed comparison.')
    return AgentStep(action='answer', intent='preview', reply=reply, listing_ids=tuple(ids),
        citations=tuple(citations), travel_references=tuple(refs), route_plans=tuple(plans))
