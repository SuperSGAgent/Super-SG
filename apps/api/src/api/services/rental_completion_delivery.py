"""Deliver current nonselectable measurements without turning them into selections."""
from types import SimpleNamespace

from api.commute.answer_contracts import RoutePlan
from api.domain.conversation_agent import AgentStep, FinalAnswer
from api.domain.conversation_language import chinese_response


def _failure_for_row(tools, row):
    from api.services.rental_completion import completion_failure_kind
    observations = {}
    for handle, source in tools.observations.items():
        if source.get('tool') == 'commute.compare':
            children = [child for child in source.get('route_observations', ())
                if child.get('listing', {}).get('listing_id') == str(row.listing_id)]
            if children:
                observations[handle] = {**source, 'route_observations': children}
        elif source.get('listing', {}).get('listing_id') == str(row.listing_id):
            observations[handle] = source
    return completion_failure_kind(SimpleNamespace(state=tools.state, search_identity=tools.search_identity,
        search_result=tools.search_result, task_id=tools.task_id,
        search_locality=getattr(tools, 'search_locality', None), observations=observations))


def completion_evidence_answer(tools):
    """Factual comparison results, guarded by ordinary source and route proof.

    The shared reference projection checks ownership, state, catalog, observation,
    revision, expiry and route numbers. Compare actual measurements to the saved
    hard goal separately from unresolved source/person eligibility.
    A useful qualified measurement retains the normal positive delivery path.
    """
    from api.domain.preference_identity import state_identity
    from api.services.rental_completion import _renderable_measured_subset, readiness
    from api.services.rental_evidence_preview import reference_summaries
    if (getattr(tools, 'search_paused', False) or getattr(tools, 'search_is_partial', False)
            or not readiness(tools).ready or readiness(tools).explicit_browsing
            or getattr(tools, 'search_result', None) is None
            or tools.search_identity != state_identity(tools.state)):
        return None
    hard_goal = next((p.value for p in tools.state.values
        if p.field.value == 'commute.max_minutes' and p.strength == 'hard'), None)
    if hard_goal is None:
        return None
    measured = tuple(reference_summaries(tools, include_over_goal=True, factual_only=True))[:3]
    if not measured or _renderable_measured_subset(tools):
        return None
    from api.services.rental_advice_delivery import _price, _source_handle
    from api.services.rental_progressive_gate import decision_for
    from api.services.rental_source_browse import _excerpt
    chinese = chinese_response(tools)
    reply = ('本轮实际核查到的结果如下：\n' if chinese else 'Results actually checked this turn:\n')
    refs, plans, citations, assumptions, quotations, facet_entries = [], [], [], [], [], []
    from api.services.rental_source_quotation import (
        excerpt_occurrences,
        issue_source_quotations,
    )
    measured_by_id = {item.row.listing_id: item for item in measured}
    rows = {row.listing_id: row for row in tools.search_result.listings
        if row.listing_id in tools.observed_listing_ids}
    scope = list(measured_by_id)
    # Failed/unmeasured members of the same current owned comparison stay distinct.
    catalog = tools.search_result.projection.catalog_revision
    for source in tools.observations.values():
        if (source.get('tool') == 'commute.compare'
                and source.get('preference_identity') == tools.search_identity
                and source.get('catalog_revision') == catalog
                and source.get('binding', {}).get('task_id') in {None, str(tools.task_id)}):
            for row in rows.values():
                if str(row.listing_id) in source.get('selected_ids', ()) and row.listing_id not in scope:
                    scope.append(row.listing_id)
    for key in scope[:3]:
        row = rows.get(key)
        if row is None:
            continue
        item = measured_by_id.get(key)
        failure = _failure_for_row(tools, row) if item is None else None
        source = _source_handle(row, tools)
        title = _excerpt(row.title, 180) if source else ('本轮核查的广告线索' if chinese else 'An advertisement checked this turn')
        reply += f'\n{scope.index(key)+1}. '
        if source:
            quotations.extend(excerpt_occurrences(title, row, source, 'title', len(reply)))
        reply += title + '\n'
        if source:
            facet_entries.append((row, decision_for(row, tools), source, None, None))
            citations.append(source)
            price = _price(row, decision_for(row, tools), tools.state, chinese=chinese)
            reply += (('广告报价：' if chinese else 'Advertised price: ')+price[0]+('。\n' if chinese else '.\n') if price else
                ('适用人数的月租口径仍待核实。\n' if chinese else 'Party-specific monthly rent remains unconfirmed.\n'))
        if item:
            refs.append(item.reference(len(reply)))
            reply += item.text
            if item.minutes > float(hard_goal):
                reply += ('这条已测参考行程超过你设定的通勤硬上限，已排除，不建议选择。\n' if chinese else
                    'This measured reference exceeds your hard commute limit and is excluded, not recommended.\n')
            else:
                reply += ('这条参考行程已测得，未超过通勤硬上限；但租金口径、租客限制等其他条件仍未确认全部符合，不能据此认定适合你，不作为推荐。\n' if chinese else
                    'This reference commute was measured and is within your hard commute limit; price basis, tenancy restrictions and other requirements are not all established as compatible. This is not a suitable-home recommendation.\n')
            citations.append(item.source)
            plans.append(RoutePlan(source=item.source, purpose='estimate'))
            for assumption in (item.departure, item.observation.get('destination_assumption')):
                if assumption and assumption not in assumptions:
                    assumptions.append(assumption)
        elif failure == 'local_limit':
            reply += ('本轮查询调用或并发受限，还没有测得这条通勤，不能判定是否符合上限。\n' if chinese else
                'Local call or concurrency limits left this commute unmeasured; compliance is undetermined.\n')
        elif failure:
            reply += ('这条路线查询失败，尚未测得可用通勤；不能把查询失败当作不合适。\n' if chinese else
                'This route query failed and no usable commute was measured; query failure is not unsuitability.\n')
        else:
            reply += ('这条通勤尚未完成当前核查，不能判定是否符合上限。\n' if chinese else
                'This commute has not been currently verified; compliance is undetermined.\n')
    from api.services.rental_advice_comparison import comparison_text
    from api.services.rental_requested_source_facets import requested_source_facets
    from api.services.rental_source_facet_delivery import (
        issue_source_facet_delivery,
        shift_facet_deliveries,
    )
    facet_deliveries, facet_quotes, facet_offset = [], [], len(reply)
    if requested_source_facets(tools.message, task_state=getattr(tools, 'task_state', None)):
        reply += comparison_text(facet_entries, chinese=chinese, state=tools.state, purpose='owned',
            source_facet_requests=requested_source_facets(tools.message, task_state=getattr(tools, 'task_state', None)), source_facets_only=True,
            quotation_occurrences=facet_quotes, facet_deliveries=facet_deliveries,
            labels=tuple(f'本轮核查来源{i+1}' if chinese else f'Checked source {i+1}' for i in range(len(facet_entries))))
        from dataclasses import replace
        quotations.extend(replace(item, reply_start=item.reply_start + facet_offset,
            reply_end=item.reply_end + facet_offset) for item in facet_quotes)
    reply += '\n'.join(assumptions) + ('\n以上是参考点之间的估算，房门接驳未计入，租客限制和空房仍需核实。你的预算、人数和通勤硬上限不变，其他未测或资料待核实的线索仍不能判定；这不是全市场无房。' if chinese else
        '\nThese are reference-endpoint estimates, excluding property access; tenancy restrictions and vacancy still need checking. Budget, party size and hard commute limits are unchanged. Other unmeasured or source-pending leads remain undetermined; this is not market-wide absence.')
    answer = AgentStep(action='answer', intent='advise', reply=reply, citations=tuple(dict.fromkeys(citations)),
        travel_references=tuple(refs), route_plans=tuple(plans))
    issue_source_quotations(answer, tools, quotations)
    return issue_source_facet_delivery(answer, tools, shift_facet_deliveries(facet_deliveries, facet_offset),
        scope_ids=tuple(entry[0].listing_id for entry in facet_entries))


def is_canonical_completion_evidence(answer, tools):
    if (not isinstance(answer, (AgentStep, FinalAnswer))
            or getattr(answer, 'action', 'answer') != 'answer' or getattr(answer, 'calls', ())):
        return False
    canonical = completion_evidence_answer(tools)
    return canonical is not None and answer.model_dump(exclude={'action','calls'}) == canonical.model_dump(exclude={'action','calls'})
