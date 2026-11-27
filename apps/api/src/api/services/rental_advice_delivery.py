"""Compose personal housing facts from a typed, owned evidence selection.

An authorized automatic comparison uses the shared current evidence objective;
an existing selected-source subset keeps its separate immutable scope. A model
does not rewrite price basis or restrictions. No search, provider request,
preference write or quota extension occurs here.
"""
from dataclasses import dataclass

from api.commute.answer_contracts import RoutePlan
from api.domain.conversation_agent import AgentStep, FinalAnswer
from api.domain.conversation_language import chinese_response
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField as F
from api.domain.room_quality import published_room_quality
from api.services.rental_decision_rationale import (
    QuestionOccurrence,
    decision_rationale,
)
from api.services.rental_progressive_gate import (
    decision_for,
    is_source_task,
    personal_publication_allowed,
)


class AdvicePresentationLimit(ValueError):
    """Complete source evidence cannot fit the existing answer contract."""


_REPLY_LIMIT = next(item.max_length for item in AgentStep.model_fields['reply'].metadata
    if getattr(item, 'max_length', None) is not None)


def _price(row, decision, state, *, chinese=True):
    """Use a coherent offer, never another room/person's normalized amount."""
    party = next((p.value for p in state.values if p.field == F.HOUSEHOLD_OCCUPANTS), None)
    if party is None and any(p.field == F.TWO_OCCUPANTS_REQUIRED and p.value is True for p in state.values):
        party = 2
    amount = decision.comparable_monthly_total
    if amount is None or decision.price_status != 'comparable':
        return None
    from api.domain.rental_price_evidence import compatible_monthly_price_proofs
    proofs = compatible_monthly_price_proofs(row, occupants=party, amount=amount)
    if not proofs:
        return None
    # The same source-local proof admits and renders this price. A whole-ad
    # parser's empty offer list is not a reason to discard a precise monthly
    # quote; another room's or party's quote is never substituted.
    proof = min(proofs, key=lambda item: (item.occupants != party, len(item.quote)))
    scope = proof.room
    labels = {'small': '小房间', 'common': '普通房', 'master': '主人房',
              'whole': '整套', 'studio': '独立套间', 'bed': '床位'}
    # The legacy proof classifier groups whole-unit and studio price scope.
    # Keep the display neutral rather than claiming either dwelling subtype.
    if scope == 'studio':
        labels['studio'] = '房源'
    english_labels = {'small': 'Small room', 'common': 'Common room', 'master': 'Master room',
                      'whole': 'Whole unit', 'studio': 'Unit', 'bed': 'Bedspace'}
    scope_label = labels.get(scope, '这间房') if chinese else english_labels.get(scope, 'Room')
    basis = ('两人总月租' if party == 2 else '广告月租') if chinese else (
        'advertised total monthly rent for two: ' if party == 2 else 'advertised monthly rent: ')
    wording = f'{scope_label}：{basis}S${amount:g}'
    if proof.period_basis == 'document_monthly_context':
        wording += ('（按广告月付口径，需确认）' if chinese else ' (advertised monthly-payment context; confirm with publisher)')
    return wording, scope_label


def _source_handle(row, tools, *, require_detail=False):
    catalog = getattr(getattr(tools.search_result, 'projection', None), 'catalog_revision', None)
    for handle, ids in tools.source_listing_ids.items():
        observation = tools.observations.get(handle, {})
        binding = observation.get('binding', {})
        if (row.listing_id not in ids or handle not in tools.sources
                or observation.get('status') != 'succeeded'
                or observation.get('tool') not in {'listings.search', 'listings.detail'}
                or observation.get('catalog_revision') != catalog
                or binding.get('task_id') is not None and binding['task_id'] != str(getattr(tools, 'task_id', ''))):
            continue
        exposed = ([observation['listing']] if isinstance(observation.get('listing'), dict) else [])
        exposed += [item for field in (('listings', 'exploration_candidates') if require_detail
                        else ('listings', 'exploration_candidates', 'candidate_index'))
                    for item in observation.get(field, ()) if isinstance(item, dict)]
        if any(str(item.get('listing_id')) == str(row.listing_id)
               and str(item.get('observation_id')) == str(row.observation_id)
               and (not require_detail or any(key in item for key in
                    ('source_excerpt', 'description', 'rental_decision', 'offer_price_basis')))
               for item in exposed):
            return handle
    return None


def _family_card_handle(row, tools):
    """Family disclosure needs actual current source cards, not index-only IDs."""
    return _source_handle(row, tools, require_detail=True)


@dataclass(frozen=True)
class AdviceProjection:
    answer: AgentStep
    question_occurrence: QuestionOccurrence | None = None
    compared_alternative_ids: tuple = ()
    displayed_source_occurrences: tuple = ()
    selection_decision: object | None = None


def _comparison_alternatives(tools, selected):
    """Current read sources can explain a blocker without qualifying a card.

    Route proof is independent of party-price eligibility. Index-only hints,
    foreign/stale sources and an instruction inside a quoted ad grant nothing.
    """
    from api.domain.rental_followthrough import (
        continued_comparison_requested,
        existing_source_comparison_requested,
        rationale_request_goal,
    )
    from api.services.rental_evidence_preview import reference_summaries
    from api.services.rental_requested_source_facets import requested_source_facets
    from api.services.rental_task_lifecycle import display_limit
    if getattr(tools, 'task_protocol', False):
        purpose = tools.task_state.purpose if tools.task_state else None
        kinds = {goal.kind for goal in purpose.goals} if purpose else set()
        if not kinds & {'personal_comparison', 'explanation'}:
            return ()
    else:
        if existing_source_comparison_requested(tools.message):
            return ()
        if (not continued_comparison_requested(tools.message)
                and rationale_request_goal(tools.message) is None
                and not requested_source_facets(tools.message, task_state=getattr(tools, 'task_state', None))):
            return ()
    remaining = min(2, display_limit(tools) - len(selected))
    if remaining <= 0:
        return ()
    measured = {item.row.listing_id: item for item in reference_summaries(
        tools, include_over_goal=True, factual_only=True)}
    from api.domain.rental_route_work import route_work_policy
    if route_work_policy(tools).deferred:
        measured = {}
    from api.services.rental_ad_families import likely_advertisement_family
    selected_rows = [row for row in tools.search_result.listings if row.listing_id in selected]
    alternatives = []
    for row in tools.search_result.listings:
        if (row.listing_id in selected or row.listing_id not in tools.observed_listing_ids
                or not personal_publication_allowed(row, tools.state)
                or not row.is_active or not row.is_latest_observation):
            continue
        handle = _family_card_handle(row, tools)
        if not handle:
            continue
        if any(likely_advertisement_family(row, previous) for previous in selected_rows):
            continue
        decision = decision_for(row, tools)
        route = measured.get(row.listing_id)
        alternatives.append((row, decision, handle, None, route))
    # Prefer the already measured unresolved offer, then actual known conflicts.
    # No route is requested here and neither kind becomes a selected candidate.
    alternatives.sort(key=lambda e: (e[4] is None, e[1].eligibility != 'excluded'))
    distinct = []
    for entry in alternatives:
        if not any(likely_advertisement_family(entry[0], prior[0]) for prior in distinct):
            distinct.append(entry)
    return tuple(distinct[:remaining])


def automatic_personal_scope(tools):
    """One selection scope for legacy and active task-v2 delivery/recovery.

    Typed owned personal goals authorize comparison of the read/proven pool.
    A model draft or a factual source selection cannot grant that authority.
    """
    if getattr(tools, 'search_paused', False):
        return False
    from api.domain.rental_route_work import route_work_policy
    # A route hold permits a factual room preview, not an automatic personal
    # fit portfolio that silently drops the user's saved commute conditions.
    if route_work_policy(tools).deferred:
        return False
    if getattr(tools, 'automatic_choice_scope', False):
        return True
    if getattr(tools, 'task_protocol', None) != 'rental-task-context-v2' or getattr(tools, 'task_state', None) is None:
        return False
    from api.services.rental_active_goals import active_goals
    return any(goal.kind == 'personal_comparison' for goal in active_goals(tools))


def source_bound_advice(tools, *, listing_ids, search_paused=False):
    projection = source_advice_projection(tools, listing_ids=listing_ids, search_paused=search_paused)
    return projection.answer if projection else None


def source_advice_projection(tools, *, listing_ids, search_paused=False):
    from api.domain.rental_route_work import route_work_policy
    route_policy = route_work_policy(tools)
    from api.domain.rental_followthrough import has_unbound_conditional_scope
    from api.domain.rental_readiness import rental_readiness
    if (search_paused or getattr(tools, 'search_paused', False) or is_source_task(tools)
            or getattr(tools, 'search_is_partial', False) or tools.state.pending_clarifications
            or tools.search_result is None or tools.search_identity != state_identity(tools.state)
            or not rental_readiness(tools.state, '' if getattr(tools, 'task_protocol', False) else tools.message).ready
            or not getattr(tools, 'task_protocol', False) and has_unbound_conditional_scope(tools.message)):
        return None
    from api.services.rental_task_lifecycle import (
        bounded_display_ids,
        display_limit,
        selection_request,
    )
    original_ids = tuple(listing_ids)
    automatic = automatic_personal_scope(tools)
    ids = tuple(dict.fromkeys(original_ids)) if automatic else bounded_display_ids(tools, original_ids)
    if not ids or len(set(original_ids)) != len(original_ids):
        return None
    rows = {row.listing_id: row for row in tools.search_result.listings}
    from api.services.rental_evidence_preview import reference_summaries
    measured = {item.row.listing_id: item for item in reference_summaries(tools, include_over_goal=True)}
    if route_policy.deferred:
        measured = {}  # No deferred route presentation or guessed duration.
    destinations = route_policy.delivery_needs_route and any(
        p.field in {F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}
        for p in tools.state.values)
    chinese = chinese_response(tools)
    portfolio = []
    source_pending = 0
    for row in rows.values():
        key = row.listing_id
        if (key not in tools.observed_listing_ids
                or not personal_publication_allowed(row, tools.state)
                or getattr(row, 'is_active', True) is False
                or getattr(row, 'is_latest_observation', True) is False):
            continue
        if destinations and key not in measured:
            # A compact catalog/index row is not a read alternative. Avoid
            # reparsing unseen inventory merely to explain a delivered choice.
            if _family_card_handle(row, tools) and decision_for(row, tools).eligibility != 'excluded':
                source_pending += 1
            continue
        decision = decision_for(row, tools)
        handle = _source_handle(row, tools)
        price = _price(row, decision, tools.state, chinese=chinese)
        if decision.eligibility != 'eligible' or not handle or not price or destinations and key not in measured:
            if handle and decision.eligibility != 'excluded':
                source_pending += 1
            continue
        portfolio.append((row, decision, handle, price, measured.get(key)))
    admitted = {entry[0].listing_id: entry for entry in portfolio}
    if not automatic and any(key not in admitted for key in ids):
        return None
    selection = None
    if automatic:
        import hashlib
        import json

        from api.domain.rental_portfolio_selection import (
            PortfolioOption,
            objective_for_state,
            select_portfolio,
        )
        from api.services.rental_ad_families import (
            diverse_rows,
            likely_advertisement_family,
        )
        proposed_order = {key: index for index, key in enumerate(original_ids)}
        tied_source_order = sorted([entry[0] for entry in portfolio],
            key=lambda row: proposed_order.get(row.listing_id, len(original_ids)))
        family_representatives = {row.listing_id for row in diverse_rows(tied_source_order)}
        options = []
        for stable_order, (row, decision, _, _, route) in enumerate(portfolio):
            features = published_room_quality(row, decision=decision).features
            scenario = None
            if route is not None:
                observation = route.observation
                raw_route = observation.get('route', {})
                destination = observation.get('destination_reference', {})
                if (raw_route.get('mode') and raw_route.get('travel_at') and destination.get('label')
                        and any(destination.get(k) for k in ('address', 'postal_code', 'latitude', 'longitude', 'coordinates', 'place_id'))):
                    scenario = hashlib.sha256(json.dumps({'mode': raw_route['mode'],
                        'travel_at': raw_route['travel_at'], 'destination': destination,
                        'scope': observation.get('measurement_scope')}, sort_keys=True, default=str).encode()).hexdigest()
            from api.domain.advisor_ranking import soft_compromise_key
            from api.domain.budget_value import nonbudget_losses, target_budget
            options.append(PortfolioOption(key=str(row.listing_id),
                soft_compromise=(nonbudget_losses(decision.candidate_evaluation)
                    if target_budget(tools.state) else soft_compromise_key(decision.candidate_evaluation)),
                liked=row.listing_id in tools.state.consultation.listing_feedback.liked_listing_ids,
                monthly_household_sgd=decision.comparable_monthly_total,
                reference_minutes=route.minutes if route else None,
                positive_features=frozenset(feature.feature for feature in features if feature.value is True),
                private_bathroom=next((feature.value for feature in features if feature.feature == 'private_bathroom'), None),
                reference_scenario=scenario, family_representative=row.listing_id in family_representatives,
                # Preserve source-proposal order only after objective facts tie;
                # it cannot override measured proximity or explicit economy.
                stable_order=proposed_order.get(row.listing_id, len(original_ids) + stable_order),
                comparison_family=min(str(peer[0].listing_id)
                    for peer in portfolio if peer[0].listing_id == row.listing_id
                    or likely_advertisement_family(row, peer[0]))))
        requested = selection_request(tools)
        # An initial model draft is not the user's requested result count.
        # Automatic comparison owns the current read/proven pool; preserve the
        # actual user bound rather than starving alternatives to a draft's size.
        count = min(display_limit(tools), requested.count if requested else display_limit(tools))
        selection = select_portfolio(options, objective_for_state(tools.state, count=count))
        selected_keys = set(selection.selected_ids)
        by_string = {str(key): key for key in admitted}
        ids = tuple(by_string[key] for key in selection.selected_ids)
        if not selected_keys:
            return None
    entries = [admitted[key] for key in ids]
    from api.services.rental_ad_families import (
        diverse_rows,
        likely_advertisement_family,
    )
    family_ready = [entry[0] for entry in entries if _family_card_handle(entry[0], tools)]
    representatives = {row.listing_id for row in diverse_rows(family_ready)}
    entries = [entry for entry in entries if entry[0].listing_id in representatives
               or not _family_card_handle(entry[0], tools)]
    ids = tuple(entry[0].listing_id for entry in entries)
    # Stable on canonical recomputation of the returned subset: a sibling must
    # be present in an actual current exposed source card, never a hidden row.
    observed_family = [row for row in tools.search_result.listings
        if row.listing_id in tools.observed_listing_ids and _family_card_handle(row, tools)]
    family_citations = []
    has_family = False
    for entry in entries:
        if not _family_card_handle(entry[0], tools):
            continue
        siblings = [row for row in observed_family
            if row.listing_id != entry[0].listing_id and likely_advertisement_family(entry[0], row)]
        if siblings:
            has_family = True
            family_citations.extend(_family_card_handle(row, tools) for row in siblings)
    portfolio_families = {row.listing_id for row in diverse_rows(
        [entry[0] for entry in portfolio if _family_card_handle(entry[0], tools)])}
    compared_portfolio = [entry for entry in portfolio if entry[0].listing_id in portfolio_families
        or not _family_card_handle(entry[0], tools)]
    alternatives = _comparison_alternatives(tools, set(ids))
    from api.domain.rental_followthrough import continued_comparison_requested
    continued = (tools.comparison_continuation if getattr(tools, 'task_protocol', False)
        else continued_comparison_requested(tools.message))
    rationale = decision_rationale(entries, portfolio=compared_portfolio,
        source_pending=0 if continued or alternatives else source_pending,
        tools=tools, chinese=chinese)
    reply = rationale.text + ('\n\n房源信息：\n' if chinese else '\n\nListing details:\n')
    if route_policy.deferred:
        reply = ('按你的限制，本轮只暂定比较已取得的广告事实。通勤未计算、未核实，既有通勤要求没有放宽；'
            '以下不是已确认匹配，也不表示找房任务整体完成。\n\n房源信息：\n' if chinese else
            'As requested, this is a provisional comparison of retrieved advertisement facts. Commutes have not been calculated or verified; '
            'existing commute requirements remain unchanged. These are not confirmed matches or overall housing completion.\n\nListing details:\n')
    requested = selection_request(tools)
    if requested and len(ids) < requested.count:
        reply += (f'你要求比较{requested.count}项；当前请求范围内仅{len(ids)}项可独立核实，比较尚未完成，不补入未请求的房源。\n' if chinese else
                  f'You requested {requested.count} options; only {len(ids)} in the requested scope are independently verified. This is partial; no unrequested alternatives were substituted.\n')
    citations, references, plans, assumptions = [], [], [], []
    displayed_sources = []
    quotations = [] if route_policy.deferred else list(rationale.quotations)
    from api.services.rental_source_quotation import (
        diagnostic_occurrences,
        issue_source_quotations,
    )
    from api.services.rental_source_quotation import (
        occurrence as quote_occurrence,
    )
    for index, (row, decision, handle, priced, route) in enumerate(entries, 1):
        price, scope = priced
        # Source title may itself contain an unmeasured advertised duration.
        title = f'{row.address}｜{scope}' if row.address else (f'广告中的{scope}' if chinese else scope)
        reply += f'\n{index}. {title}\n{price}' + ('。' if chinese else '. ')
        from api.domain.budget_value import target_budget
        target = target_budget(tools.state)
        if target and decision.comparable_monthly_total is not None:
            from decimal import Decimal
            within = decision.comparable_monthly_total <= Decimal(str(target.value))
            reply += (('目标预算内参考。' if within else '高于目标预算的取舍选择。') if chinese else
                ('Within-target reference. ' if within else 'Above-target tradeoff. '))
        if selection is not None and index > 1:
            from api.domain.rental_portfolio_selection import relative_advantages
            selected_options = {option.key: option for option in options}
            advantage = relative_advantages(selected_options[str(entries[0][0].listing_id)],
                selected_options[str(row.listing_id)], selection.objective)
            if advantage.monthly_saving_sgd is not None:
                saving = f'{advantage.monthly_saving_sgd:g}'
                reply += (f'省钱选择：广告月租比第1套低S${saving}，额外费用仍按各房源核对。' if chinese else
                    f'Lower-rent alternative: advertised monthly rent is S${saving} less than option 1; check each offer’s extra charges separately. ')
            if advantage.reference_minutes_saved is not None:
                # Individual durations below carry exact route references. A
                # derived delta is not itself a provider measurement.
                reply += ('通勤取舍：同一场景的已测参考行程比第1套短，具体时间见各项，房门接驳未计入。' if chinese else
                    'Commute alternative: the measured same-scenario reference journey is shorter than option 1; see each duration below, excluding doorstep access. ')
        citations.append(handle)
        from api.services.rental_soft_compromises import compromise_text
        reply += compromise_text(decision, chinese=chinese, state=tools.state)
        features = published_room_quality(row, decision=decision).features
        qualities = []
        for feature in features:
            if feature.feature == 'window':
                qualities.append(('有窗' if feature.value else '无窗') if chinese else ('with a window' if feature.value else 'windowless'))
            elif feature.feature == 'private_bathroom':
                qualities.append(('有独立卫生间' if feature.value else '未配独立卫生间') if chinese else ('private bathroom' if feature.value else 'no private bathroom'))
            elif feature.feature == 'room_area_sqm':
                qualities.append(f'广告标注房间面积{feature.value:g}平方米' if chinese else f'advertised room area {feature.value:g} square metres')
        if qualities:
            reply += ('广告注明' + '、'.join(qualities) + '。' if chinese else 'The advertisement states: ' + ', '.join(qualities) + '. ')
        from api.domain.rental_claim_projection import project_rental_claims
        material = project_rental_claims(row, decision)
        diagnostic = ''.join(material.diagnostic_texts(chinese=chinese))
        diagnostic_terms = (*material.source_terms, *material.terms)
        # A contradiction disclosure may already quote the complete paragraph
        # which proves other rules. Keep that disclosure and its original source
        # occurrence instead of printing the same paragraph again as a fact.
        diagnostic_sources = {(item.field, (item.source_start, item.source_end), item.text)
            for item in diagnostic_occurrences(diagnostic, row, handle, diagnostic_terms, 0)}
        facts = {}
        # Neutral disclosure is source authority, not a claim of preference
        # satisfaction. Clearance passes must not disappear, nor become fit
        # reasons. Contradictory topics retain the shared diagnostic path.
        for claim in material.for_purpose('personal_comparison'):
            if claim.kind != 'source_fact':
                continue
            for term in claim.evidence:
                if (not term.quote or term.topic in rationale.covered_topics):
                    continue
                if (term.field, term.span, term.quote) in diagnostic_sources:
                    continue
                if term.topic in {'occupant_gender', 'cooking', 'landlord_resident', 'visitors', 'overnight_visitors', 'pets', 'smoking'}:
                    # One original paragraph may prove several rule topics.
                    # Repeat neither that paragraph nor its quotation proof per
                    # topic. Different occurrences/fields/scopes remain distinct;
                    # the complete original span is never clipped or summarised.
                    # Bare gender aliases retain their existing collapse rule.
                    key = ((term.scope, term.topic) if term.topic == 'occupant_gender'
                        else (term.scope, term.field, term.span, term.quote))
                    facts.setdefault(key, term)
        if facts:
            for scope in dict.fromkeys(term.scope for term in facts.values()):
                unresolved = scope != 'selected_room'
                reply += (('广告规定原话（具体房间适用范围尚待核实）：“' if unresolved else '相关规定原话：“') if chinese else
                    ('Advertisement rules (applicability to this room remains unverified): “' if unresolved else 'Source rules (original wording): “'))
                for number, term in enumerate(term for term in facts.values() if term.scope == scope):
                    if number:
                        reply += '；' if chinese else '; '
                    quotations.append(quote_occurrence(row, handle, term.field, *term.span, len(reply)))
                    reply += term.quote
                reply += '”。' if chinese else '”. '
        quotations.extend(diagnostic_occurrences(diagnostic, row, handle,
            diagnostic_terms, len(reply)))
        reply += diagnostic
        if route:
            reply += '\n'
            references.append(route.reference(len(reply)))
            reply += route.text
            citations.append(route.source)
            plans.append(RoutePlan(source=route.source, purpose='estimate'))
            for item in route.annotations:
                if item and item not in assumptions:
                    assumptions.append(item)
        reply += '\n'
    if alternatives:
        reply += ('\n其他已读线索的具体对比与阻碍（不是适合你的房源推荐）：\n' if chinese else
            '\nSpecific comparisons and blockers in other read sources (not suitable-home recommendations):\n')
        for row, decision, handle, _, route in alternatives:
            label = row.address or row.source_name
            reply += '\n'
            start = len(reply)
            reply += f'{label}：'
            displayed_sources.append({'listing_id': str(row.listing_id),
                'observation_id': str(row.observation_id), 'source': handle,
                'text': label, 'start': start, 'end': start + len(label)})
            citations.append(handle)
            if decision.eligibility == 'eligible' and _price(row, decision, tools.state, chinese=chinese):
                reply += ('这项广告的报价及入住条件有适用证据，以下只作当前已读资料对照，不是空房确认。' if chinese else
                    'The advertised price and tenancy terms have applicable evidence; this is a comparison of read source facts, not a vacancy confirmation. ')
            elif decision.eligibility == 'eligible':
                reply += ('当前人数适用的完整月租报价仍待核实，不能只按记录数字认定符合预算。' if chinese else
                    'A complete monthly quote for your party remains unverified; a recorded number alone does not establish budget fit. ')
            from api.domain.rental_claim_projection import project_rental_claims
            projection = project_rental_claims(row, decision)
            diagnostic = ''.join(projection.diagnostic_texts(chinese=chinese))
            quotations.extend(diagnostic_occurrences(diagnostic, row, handle,
                (*projection.source_terms, *projection.terms), len(reply)))
            reply += diagnostic
            if 'monthly_offer_not_linked_to_requested_party' in decision.price_issues:
                reply += ('当前人数适用的月租口径仍待核实；其他入住人数或未核实计价周期的数字不能套用，也不能认定符合月租预算。' if chinese else
                    'An applicable monthly price for your party is unverified; a different party size or unverified billing period cannot be substituted or establish budget fit. ')
            if route:
                reply += ('沿用当前有效的参考行程记录，并非新测房门到学校：\n' if chinese else
                    'Using the existing valid reference record, not a newly measured doorstep journey:\n')
                references.append(route.reference(len(reply)))
                reply += route.text
                citations.append(route.source)
                plans.append(RoutePlan(source=route.source, purpose='estimate'))
                for item in route.annotations:
                    if item and item not in assumptions:
                        assumptions.append(item)
                soft_goal = next((p.value for p in tools.state.values
                    if p.field == F.COMMUTE_MAX_MINUTES and p.strength == 'soft'), None)
                if soft_goal is not None and route.minutes > soft_goal:
                    reply += ('行程超过你的软偏好，不等于违反硬限制；报价等阻碍需另看。' if chinese else
                        'This exceeds your soft preference, not a hard limit; price and other blockers remain separate. ')
            else:
                reply += ('当前有效参考行程仍待核实，不据此认定太远。' if chinese else
                    'A current valid reference journey is still unverified; that does not establish it is too far. ')
            reply += '\n'
        reply += ('以上仅比较当前已读线索的已知条件和阻碍，不是全市场穷尽或空房确认；待核线索不能补成适合你的完整选择。' if chinese else
            'This compares known facts and blockers in the current read scope, not the whole market or confirmed vacancies; pending sources are not complete suitable options.')
    elif continued and len(entries) < 2:
        reply += ('\n继续比较尚未完成：当前已读资料还不足以交付另一项具体对照，不能把重复保留项当作新增比较，也不能据此判断市场没有选择。' if chinese else
            '\nContinued comparison remains incomplete: the current read evidence does not support another concrete comparison. Repeating the retained option is not new progress or evidence of market-wide absence.')
        stop = getattr(tools, 'exploration_stop_reason', None)
        reasons = {'tool_budget_reserved': ('本轮工具额度已用完。', 'The turn tool allowance is exhausted.'),
            'time_budget_reserved_for_answer': ('剩余时间需留给答案交付，不能再合法开始一轮核查。', 'Remaining time is reserved for delivery; another legal check cannot start.'),
            'token_budget_reserved_for_answer': ('剩余内容额度需留给答案交付。', 'Remaining token allowance is reserved for delivery.'),
            'current_worklist_exhausted_evidence_pending': ('当前可执行工作列表已检查，仍有资料待核实；不是全市场已查完。', 'The current actionable worklist has been checked; evidence remains pending, not the whole market exhausted.')}
        if stop in reasons:
            reply += reasons[stop][0 if chinese else 1]
    from api.services.candidate_pool import comparison_delivery_status
    from api.services.rental_advice_comparison import comparison_text
    from api.services.rental_requested_source_facets import requested_source_facets
    delivery_status = comparison_delivery_status(tools)
    comparison_offset, facet_quotations, facet_deliveries = len(reply), [], []
    if alternatives:
        reply += comparison_text([*entries, *alternatives], chinese=chinese, state=tools.state,
            labels=[*(('保留项' if chinese else 'Retained option') if len(entries) == 1 else
                (f'保留项{i+1}' if chinese else f'Retained option {i+1}') for i in range(len(entries))),
                *(f'待核线索{i+1}' if chinese else f'Pending source {i+1}' for i in range(len(alternatives)))],
            delivery_status=delivery_status, quotation_occurrences=facet_quotations,
            source_facet_requests=requested_source_facets(tools.message, task_state=getattr(tools, 'task_state', None)), facet_deliveries=facet_deliveries)
    else:
        reply += comparison_text(entries, chinese=chinese, state=tools.state, delivery_status=delivery_status,
            quotation_occurrences=facet_quotations,
            source_facet_requests=requested_source_facets(tools.message, task_state=getattr(tools, 'task_state', None)), facet_deliveries=facet_deliveries)
    from dataclasses import replace
    quotations.extend(replace(item, reply_start=item.reply_start + comparison_offset,
        reply_end=item.reply_end + comparison_offset) for item in facet_quotations)
    if has_family:
        reply += ('\n地址、报价与条款高度相似的多条广告按一组线索比较；未确认是否同一间实体房间，原始广告记录均保留。' if chinese else
            '\nHighly similar advertisements with matching address, price and terms count as one comparison family; the physical-room identity is unconfirmed and all original records are retained.')
        citations.extend(family_citations)
    if assumptions:
        reply += '\n' + ' '.join(assumptions)
    if measured:
        reply += ('\n以上按参考起终点估算，房门到车站及校内接驳尚未计入，班次不是实时保证。' if chinese else
                  '\nTravel uses reference endpoints, excluding unverified property-to-station and campus access. Service times are not real-time guarantees.')
    reply += ('\n这是基于现有广告的比较；当前空房、最终租金和合同细则仍需向发布方确认。' if chinese else
              '\nAvailability, final rent and contract terms still need confirmation with the publisher.')
    occurrence = None
    if rationale.question is not None:
        import hashlib

        reply += '\n'
        start = len(reply)
        reply += rationale.question.text
        occurrence = QuestionOccurrence(question=rationale.question, reply_start=start,
            reply_end=len(reply), final_reply_sha256=hashlib.sha256(reply.encode()).hexdigest())
    if len(reply) > _REPLY_LIMIT:
        # Never truncate a source quote, drop a restriction or raise the public
        # response cap. The task finalizer owns truthful partial delivery.
        raise AdvicePresentationLimit('ANSWER.SOURCE_PRESENTATION_LIMIT')
    answer = AgentStep(action='answer', intent='preview', reply=reply, listing_ids=ids,
        citations=tuple(dict.fromkeys(citations)), travel_references=tuple(references),
        route_plans=tuple(plans))
    issue_source_quotations(answer, tools, quotations)
    from api.services.rental_source_facet_delivery import (
        issue_source_facet_delivery,
        shift_facet_deliveries,
    )
    issue_source_facet_delivery(answer, tools, shift_facet_deliveries(facet_deliveries, comparison_offset),
        scope_ids=tuple(entry[0].listing_id for entry in (*entries, *alternatives)))
    return AdviceProjection(answer=answer, question_occurrence=occurrence,
        compared_alternative_ids=tuple(entry[0].listing_id for entry in alternatives),
        displayed_source_occurrences=tuple(displayed_sources), selection_decision=selection)


def source_advice_question_occurrence(answer, tools):
    """Exact canonical server projection, not a substring/prose intent detector."""
    projection = source_advice_projection(tools, listing_ids=answer.listing_ids)
    if projection is None:
        return None
    canonical = projection.answer
    if getattr(tools, 'task_protocol', None) == 'rental-task-context-v2':
        from api.services.rental_completion import compose_task_auxiliaries
        canonical = compose_task_auxiliaries(canonical, tools)
    if canonical.model_dump(exclude={'action', 'calls'}) != answer.model_dump(exclude={'action', 'calls'}):
        return None
    return projection.question_occurrence


def is_canonical_source_advice(answer, tools):
    if not isinstance(answer, (AgentStep, FinalAnswer)) or getattr(answer, 'calls', ()):
        return False
    canonical = source_bound_advice(tools, listing_ids=answer.listing_ids)
    if canonical is not None and getattr(tools, 'task_protocol', None) == 'rental-task-context-v2':
        from api.services.rental_completion import compose_task_auxiliaries
        canonical = compose_task_auxiliaries(canonical, tools)
    return canonical is not None and answer.model_dump(exclude={'action', 'calls'}) == canonical.model_dump(exclude={'action', 'calls'})


def source_bound_advice_subset(tools, *, listing_ids):
    """Recover only independently valid members of an existing selection.

    Existing selection subsets never substitute candidates. An explicitly
    authorized automatic matching scope instead compares the whole current
    read/admitted portfolio before its output count, just as normal delivery.
    Both paths retain omitted IDs and share canonical answer validation.
    """
    from api.services.rental_task_lifecycle import bounded_display_ids
    if automatic_personal_scope(tools):
        projection = source_advice_projection(tools, listing_ids=listing_ids)
        if projection is None:
            return None, ()
        from uuid import UUID
        omissions = projection.selection_decision.omissions if projection.selection_decision else ()
        return projection.answer, tuple(UUID(key) for key, _ in omissions)
    ids = bounded_display_ids(tools, listing_ids)
    if not ids:
        return None, ()
    accepted, omitted = [], []
    for key in ids:
        if source_bound_advice(tools, listing_ids=(key,)) is None:
            omitted.append(key)
        else:
            accepted.append(key)
    if not accepted:
        return None, tuple(omitted)
    answer = source_bound_advice(tools, listing_ids=tuple(accepted))
    return answer, tuple(key for key in ids if answer is None or key not in answer.listing_ids)
