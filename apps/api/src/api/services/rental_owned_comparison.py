"""Factual comparison of the exact owned displayed sources reread this turn.

This is not personal matching, discovery, current vacancy confirmation, or a
route reuse path. No cards or inherited numeric travel claims are emitted.
"""
from api.domain.conversation_agent import AgentStep, FinalAnswer
from api.domain.conversation_language import chinese_response
from api.domain.preferences import PreferenceField as F
from api.domain.rental_followthrough import existing_source_comparison_goal
from api.services.rental_source_consultation import _read_sources


def comparison_ids(tools, *, typed_owned_scope=False):
    if getattr(tools, 'task_protocol', False):
        purpose = tools.task_state.purpose if tools.task_state else None
        allowed = {str(key): key for key in tools.historical_listing_ids}
        return tuple(dict.fromkeys(allowed[key] for goal in purpose.goals
            if goal.kind in {'owned_comparison', 'source_inspection'} for key in goal.listing_ids
            if key in allowed)) if purpose else ()
    goal = existing_source_comparison_goal(tools.message, typed_owned_scope=typed_owned_scope)
    if (goal is None or goal.unresolved_addition
            or getattr(tools, 'context_reset', False)):
        return ()
    owned = getattr(tools, 'historical_listing_ids', set())
    ids = tuple(dict.fromkeys(getattr(tools, 'baseline_listing_ids', ())))
    from api.domain.rental_source_references import scoped_source_refs
    refs, scope = scoped_source_refs(goal.reference_text, getattr(tools, 'source_consultation_refs', ()))
    if scope.hidden or scope.ambiguous:
        return ()
    if scope.latest or scope.role:
        by_id = {str(key): key for key in owned}
        ids = tuple(dict.fromkeys(by_id[ref['listing_id']] for ref in refs if ref.get('listing_id') in by_id))
    sequences = [int(ref['display_sequence']) for ref in refs if ref.get('display_sequence', '').isdigit()]
    if sequences:
        latest = str(max(sequences))
        current_display = {ref['listing_id'] for ref in refs if ref.get('display_sequence') == latest}
        ids = tuple(key for key in ids if str(key) in current_display)
    minimum = 1 if typed_owned_scope else 2
    if not minimum <= len(ids) <= 3 or not set(ids) <= owned:
        return ()
    # Resolve selectors against the latest actually displayed group only.
    # An unrelated demonstrative ("这个软偏好") must not bind a housing ID.
    import re

    from api.services.rental_source_consultation import _ordinal_index
    ordinals = re.findall(r'第([^\s，。；;：:\n]{1,12}?)(?:套|条|个)', goal.reference_text)
    if ordinals:
        indexes = tuple(dict.fromkeys(_ordinal_index(value) for value in ordinals))
        if (len(indexes) < minimum or any(index is None or index >= len(ids) for index in indexes)):
            return ()
        ids = tuple(ids[index] for index in indexes)
    else:
        from types import SimpleNamespace

        from api.services.rental_source_scope import aliases
        named = {key for key in ids for ref in refs if ref.get('listing_id') == str(key)
            and any(name.casefold() in goal.reference_text.casefold()
                for name in aliases(SimpleNamespace(title=ref.get('title', ''))))}
        if named:
            if len(named) < minimum:
                return ()
            ids = tuple(key for key in ids if key in named)
        else:
            generic_reference = r'(?:刚才|之前|已展示|已显示|已经看过|看过|的|这些|两套|二套|三套|[123]套|选择|房源|选项|广告|卧室|房间|\s)+'
            if typed_owned_scope:
                generic_reference = r'(?:' + generic_reference + r'|本轮实际查到的(?:房源|广告))'
            if goal.count_text is None and not re.fullmatch(generic_reference, goal.reference_text):
                return ()  # Unknown names/demonstratives cannot expand the group.
    if goal.count_text and _ordinal_index(goal.count_text) != len(ids)-1:
        return ()

    return ids


def owned_source_comparison(tools, *, allow_partial=False):
    if getattr(tools, 'task_protocol', False) and (tools.task_state.purpose is None
            or not any(goal.kind == 'owned_comparison' for goal in tools.task_state.purpose.goals)):
        return None
    ids = comparison_ids(tools)
    if not ids:
        return None
    sources = _read_sources(tools, listing_ids=ids)
    complete = tuple(row.listing_id for row, _ in sources) == ids
    if not complete and not (allow_partial and getattr(tools, 'owned_comparison_completion_attempted', False)):
        return None
    if sources and not getattr(tools, 'search_is_partial', False):
        return None
    if any(o.get('tool') in {'listings.search', 'commute.check', 'commute.compare'}
           for o in tools.observations.values()):
        return None  # This receipt cannot pretend an executed wider task was absent.
    from api.domain.rental_price_evidence import compatible_monthly_price_proofs
    from api.services.rental_advice_comparison import comparison_text
    from api.services.rental_progressive_gate import decision_for
    from api.services.rental_requested_source_facets import requested_source_facets
    from api.services.rental_source_browse import _excerpt
    party = next((p.value for p in tools.state.values if p.field == F.HOUSEHOLD_OCCUPANTS), None)
    chinese = chinese_response(tools)
    requests = requested_source_facets(tools.message,
        task_state=getattr(tools, 'task_state', None), include_rules=True)
    rule_topics = {request.feature for request in requests}
    lines, entries, quotations = [], [], []
    from dataclasses import replace

    from api.services.rental_source_quotation import (
        diagnostic_occurrences,
        excerpt_occurrences,
        issue_source_quotations,
        occurrence,
    )
    for row, handle in sources:
        index = ids.index(row.listing_id) + 1
        decision = decision_for(row, tools)
        proofs = (compatible_monthly_price_proofs(row, occupants=party,
            amount=decision.comparable_monthly_total)
            if party is not None and not tools.state.pending_clarifications and decision.price_status == 'comparable'
            and decision.comparable_monthly_total is not None else ())
        if proofs:
            proof = min(proofs, key=lambda p: (p.occupants != party, len(p.quote)))
            priced = (f'报价原文：“{proof.quote}”。' if chinese else
                f'Source price quotation: “{proof.quote}”. ')
        else:
            # Factual source access does not depend on suitability. Retain the
            # current literal text without inventing a room/party/month total.
            priced = (f'广告原文节选：“{_excerpt(row.description, 700)}”。报价的房型、人数和周期尚不能确认，不能当作你适用的总月租。' if chinese else
                f'Current advertisement excerpt: “{_excerpt(row.description, 700)}”. Room, party and price period remain unconfirmed; this is not an applicable total monthly rent.')
        from api.domain.rental_claim_projection import project_rental_claims
        material = project_rental_claims(row, decision)
        conflicts = tuple(state for state in material.topic_material_states if state.outcome == 'conflict')
        labels = ({'monthly_budget':'预算上限', 'occupant_gender':'入住性别要求',
            'roommate_occupant':'入住人数或资格要求', 'tenant_qualification':'入住资格要求',
            'cooking':'做饭要求', 'landlord_resident':'屋主同住要求',
            'visitors':'访客要求', 'overnight_visitors':'过夜访客要求', 'pets':'宠物要求',
            'smoking':'吸烟要求', 'private_bathroom':'独立卫生间要求', 'commute':'通勤硬上限'} if chinese else
            {'monthly_budget':'budget ceiling', 'occupant_gender':'occupant gender restriction',
            'roommate_occupant':'occupancy or eligibility requirement', 'tenant_qualification':'tenant eligibility',
            'cooking':'cooking requirement', 'landlord_resident':'owner co-residence requirement',
            'visitors':'visitor requirement', 'overnight_visitors':'overnight visitor requirement',
            'pets':'pet requirement', 'smoking':'smoking requirement', 'private_bathroom':'private bathroom requirement',
            'commute':'hard commute limit'})
        if conflicts:
            reasons = tuple(dict.fromkeys(labels.get(c.topic, '入住规则' if chinese else 'tenancy restriction') for c in conflicts))
            priced += ('不符合你当前的'+'、'.join(reasons)+'，不建议选它。' if chinese else
                'This conflicts with your current '+', '.join(reasons)+'; I do not recommend choosing it. ')
        else:
            priced += ('是否适合还要结合入住限制、租期和空房情况核实。' if chinese else
                'Suitability still depends on checking restrictions, lease terms and vacancy. ')
        heading = f'{index}. {_excerpt(row.title, 200)}\n'
        local_quotes = list(excerpt_occurrences(_excerpt(row.title, 200), row, handle, 'title', len(f'{index}. ')))
        if proofs:
            for span in proof.source_spans:
                start = priced.find(span.quote)
                if start >= 0:
                    local_quotes.append(occurrence(row, handle, span.field, span.start, span.end,
                        len(heading) + start))
        else:
            excerpt = _excerpt(row.description, 700)
            start = priced.find(excerpt)
            if excerpt and start >= 0:
                local_quotes.extend(excerpt_occurrences(excerpt, row, handle, 'description', len(heading) + start))
        diagnostic = ''.join(material.diagnostic_texts(chinese=chinese, outcomes={'needs_source', 'needs_user'}))
        local_quotes.extend(diagnostic_occurrences(diagnostic, row, handle,
            (*material.source_terms, *material.terms), len(heading) + len(priced)))
        priced += diagnostic
        # Reuse the complete source-validated term ledger, including passes:
        # a pass is an attributed source statement here, never personal fit.
        for topic, name, english in (
            ('occupants', '入住人数', 'occupancy'),
            ('occupant_gender', '性别限制', 'gender restrictions'),
            ('tenant_qualification', '入住资格条款', 'tenant eligibility terms'),
        ):
            if topic not in rule_topics or topic in material.conflicted_topics:
                continue  # The existing complete conflict diagnostic owns it.
            terms = tuple(dict.fromkeys(term for term in (*material.terms, *material.source_terms)
                if term.topic == topic))
            if terms:
                # Distinct source clauses remain distinct; exact repeated words
                # within this same topic need no second copy in the answer.
                quotes = tuple(dict.fromkeys(term.quote for term in terms))
                fragment = ((f'广告关于{name}的原文：' + '；'.join('“'+q+'”' for q in quotes) + '。')
                    if chinese else f'Source {english}: ' + '; '.join('“'+q+'”' for q in quotes) + '. ')
                if any(term.scope != 'selected_room' for term in terms):
                    fragment += ('具体房间适用范围仍待核实。' if chinese else 'Applicability to the selected room remains unverified. ')
                if topic == 'tenant_qualification':
                    fragment += ('资格条款仅以上述原文明示的引用为准；未明确写出的国籍规定仍待核实，职业、学生或其他资格不能补全未明示的国籍条件，国旗、语言或姓名也不能证明国籍要求。' if chinese else
                        'Explicit eligibility terms are only those quoted above; nationality rules not explicitly stated remain unverified. Employment, student or other qualifications, flags, language or names cannot fill unstated nationality conditions. ')
                local_quotes.extend(diagnostic_occurrences(fragment, row, handle, terms, len(heading)+len(priced)))
            elif topic == 'occupants':
                from api.domain.rental_decision import assessment_input, source_snapshot
                evidence = source_snapshot(assessment_input(row)).evidence['max_occupants']
                if evidence.normalized_value is not None:
                    fragment = (f'来源记录的入住人数上限为{evidence.normalized_value}人；这是广告记录，不是空房确认。' if chinese else
                        f'The source record gives a maximum occupancy of {evidence.normalized_value}; this is not vacancy confirmation. ')
                else:
                    fragment = ('入住人数尚无已核实的适用来源依据；不能推定允许单人或多人入住。' if chinese else
                        'Applicable occupancy evidence remains unverified; neither single nor multiple occupancy is assumed. ')
            elif topic == 'tenant_qualification':
                fragment = ('国籍限制尚无单独核实的明确来源条款；不能从国旗、语言、姓名或其他资格推断，未核实不等于没有限制。' if chinese else
                    'Nationality restrictions have no separately verified explicit source terms; flags, language, names or other eligibility do not establish them. Unknown is not unrestricted. ')
            else:
                fragment = (f'{name}尚无已核实的明确来源条款；未核实不等于没有限制。' if chinese else
                    f'Explicit source terms for {english} remain unverified; unknown does not mean unrestricted. ')
            priced += fragment
        if 'bedroom_arrangement' in rule_topics:
            from api.domain.rental_room_facets import published_room_comparison_facets
            bed = next(f for f in published_room_comparison_facets(row, decision=decision) if f.feature == 'bed_size')
            if bed.evidence:
                text = '；'.join('“'+q+'”' for q in dict.fromkeys(e.quote for e in bed.evidence))
                fragment = ('卧室床位安排原文：'+text+'。' if chinese else 'Source bed arrangement: '+text+'. ')
                local_quotes.extend(diagnostic_occurrences(fragment, row, handle, bed.evidence, len(heading)+len(priced)))
            else:
                fragment = ('卧室床位安排仍待核实。' if chinese else 'Bed arrangement remains unverified. ')
            priced += fragment + ('床型或单人入住人数本身不能证明独享卧室，是否同房仍需对应房间的明确条款。' if chinese else
                'Bed type or single occupancy alone does not prove an exclusively occupied bedroom; the room-specific sharing terms still matter. ')
        quotations.append(tuple(item for item in local_quotes if item is not None))
        lines.append(heading+priced)
        entries.append((row, decision, handle, None, None))
    intro = ('先只对比刚才这些广告的房间条件和报价：\n' if chinese else
        'Let us compare the room features and advertised prices of these previously shown ads only:\n')
    ending = ('\n这次没查新房或重算路线，以上不是空房确认。' if chinese else
        '\nNo new homes were searched or routes recalculated; this is not a vacancy confirmation.')
    if len(ids) < 2:
        intro = ('目前只实际展示过这一条广告，先逐项核对它的报价和房间事实；还缺另一条已展示来源，不能假装完成两套房源对比：\n'
            if chinese else 'Only one source has actually been displayed. I can verify its advertised price and room facts, but a second disclosed source is missing; a two-listing comparison is incomplete:\n')
    if not complete:
        missing = [str(index+1) for index, key in enumerate(ids)
            if key not in {row.listing_id for row, _ in sources}]
        import re
        failures = tuple(dict.fromkeys(o.get('code') for o in tools.observations.values()
            if o.get('tool') == 'listings.detail' and o.get('status') == 'failed'
            and o.get('listing_id') in {str(key) for key in ids}
            and re.fullmatch(r'[A-Z][A-Z0-9_.]{0,95}', o.get('code', ''))))
        if chinese:
            intro = ('目前只能交付已读成的广告资料，尚未完成你指定的全部对比：\n' if sources else
                '这轮还没读成你指定的广告原文，报价和房间条件对比尚未完成。\n')
            ending = ('\n第'+'、'.join(missing)+'项的当前原文尚未核实，不能据此确认报价、限制或房间条件。'+ending)
        else:
            intro = ('Only the successfully read source facts are available; the requested comparison is incomplete:\n' if sources else
                'The requested current source texts were not read successfully; the price and room-feature comparison is incomplete.\n')
            ending = ('\nCurrent source text remains unverified for item(s) '+', '.join(missing)+
                '; prices, restrictions and room features cannot be confirmed.'+ending)
        if failures:
            ending += ('本轮部分广告原文读取失败，未读成的部分不能下结论。' if chinese else
                ' Some advertisement reads failed this turn; unread source facts remain unconfirmed.')
    facet_quotations, facet_deliveries = [], []
    reply = intro+'\n\n'.join(lines)+comparison_text(entries,chinese=chinese,state=tools.state,purpose='owned', quotation_occurrences=facet_quotations, facet_deliveries=facet_deliveries,
            source_facet_requests=tuple(request for request in requests if request.feature not in
                {'occupants', 'occupant_gender', 'tenant_qualification', 'bedroom_arrangement'}),
            labels=tuple(f"第{ids.index(entry[0].listing_id)+1}项" if chinese else
                f"Option {ids.index(entry[0].listing_id)+1}" for entry in entries))+ending
    from api.services.rental_advice_delivery import (
        _REPLY_LIMIT,
        AdvicePresentationLimit,
    )
    if len(reply) > _REPLY_LIMIT:
        raise AdvicePresentationLimit('ANSWER.SOURCE_PRESENTATION_LIMIT')
    answer = AgentStep(action='answer', intent='advise', reply=reply,
        citations=tuple(handle for _, handle in sources))
    positioned, offset = [], len(intro)
    for line, local in zip(lines, quotations, strict=True):
        positioned.extend(replace(item, reply_start=item.reply_start + offset,
            reply_end=item.reply_end + offset) for item in local)
        offset += len(line) + 2
    offset = len(intro + '\n\n'.join(lines))
    positioned.extend(replace(item, reply_start=item.reply_start + offset,
        reply_end=item.reply_end + offset) for item in facet_quotations)
    issue_source_quotations(answer, tools, positioned)
    from api.services.rental_source_facet_delivery import (
        issue_source_facet_delivery,
        shift_facet_deliveries,
    )
    return issue_source_facet_delivery(answer, tools, shift_facet_deliveries(facet_deliveries, offset),
        scope_ids=tuple(row.listing_id for row, _ in sources))


def is_canonical_owned_comparison(answer, tools):
    if (not isinstance(answer, (AgentStep, FinalAnswer))
            or getattr(answer, 'action', 'answer') != 'answer' or getattr(answer, 'calls', ())):
        return False
    canonical = comparison_outcome(tools)
    if canonical is not None and getattr(tools, 'task_protocol', None) == 'rental-task-context-v2':
        from api.services.rental_completion import compose_task_auxiliaries
        canonical = compose_task_auxiliaries(canonical, tools)
    return canonical is not None and answer.model_dump(exclude={'action','calls'}) == canonical.model_dump(exclude={'action','calls'})


def comparison_outcome(tools):
    """Only current typed receipts, or an explicit incomplete-work outcome."""
    from api.services.rental_advice_delivery import AdvicePresentationLimit
    try:
        return owned_source_comparison(tools) or owned_source_comparison(tools, allow_partial=True)
    except AdvicePresentationLimit:
        return None  # A size-blocked receipt is no canonical delivered claim.


def comparison_calls(tools, *, attempted_ids=(), queued_calls=(), tools_remaining, seconds_remaining):
    """Schedule exact requested reads inside the original work allowance.

    A failed attempt remains attempted. Existing queued actions keep their slots;
    the source comparison never adds discovery, routes, IDs or retry quota.
    """
    from api.domain.conversation_agent import ReadHome, UpdatePreferences
    ids = comparison_ids(tools)
    if not ids or seconds_remaining < .5 or tools_remaining <= 0:
        return ()
    attempted = set(attempted_ids)
    queued = tuple(queued_calls)
    pending_reads = {call.listing_id for call in queued if isinstance(call, ReadHome) and call.listing_id in ids}
    reserved = sum(isinstance(call, UpdatePreferences) for call in queued) + len(pending_reads-attempted)
    slots = max(0, tools_remaining-reserved)
    succeeded = {row.listing_id for row, _ in _read_sources(tools, listing_ids=ids)}
    return tuple(ReadHome(tool='listings.detail', listing_id=key) for key in ids
        if key not in attempted | pending_reads | succeeded)[:slots]


def comparison_scope_clarification(tools):
    """Unresolved owned subset is a clarification, never arbitrary source reads."""
    if (existing_source_comparison_goal(tools.message) is None
            or getattr(tools, 'unresolved_update_receipt', None) is not None
            or getattr(tools, 'context_reset', False) or comparison_ids(tools)):
        return None
    chinese = chinese_response(tools)
    paused = getattr(tools, 'search_paused', False)
    question = AgentStep(action='answer', intent='ask', reply=(
        ('找房仍暂停。' if paused else '') +
        '尚未确定你要比较的完整已展示广告集合，请明确广告名称或序号。我不会加入未展示来源、任取两套或声称已完成比较。'
        if chinese else ('Search remains paused. ' if paused else '') +
        'The complete set of displayed advertisements to compare is unresolved. Please identify their names or ordinals. I will not add undisclosed sources, choose an arbitrary pair or claim the comparison is complete.'))

    # A scope question does not complete the comparison, but must not erase a
    # separately validated current-turn update. Compose only the owned typed
    # receipt; never trust arbitrary model text as a save confirmation.
    patch = getattr(tools, 'patch', None)
    if patch is not None and (patch.operations or patch.acknowledgements):
        from api.services.requirement_receipts import requirement_receipt
        receipt = requirement_receipt(tools)
        return question.model_copy(update={
            'reply': receipt.reply + ' ' + question.reply,
            # The receipt is the first segment, so its exact user-goal offsets
            # remain unchanged. The source-scope question carries no claims.
            'travel_references': receipt.travel_references,
        })
    return question
