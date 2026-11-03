"""Complete owned displayed-ad inspection using existing bounded detail tools."""
import re
from dataclasses import dataclass
from types import SimpleNamespace

from api.domain.conversation_agent import AgentStep, FinalAnswer, ReadHome
from api.domain.conversation_language import chinese_response
from api.domain.preference_identity import state_identity
from api.domain.rental_followthrough import (
    rental_search_control,
    source_consultation_clauses,
    source_consultation_requested,
)
from api.domain.rental_source_references import scoped_source_refs
from api.services.rental_source_browse import _excerpt
from api.services.rental_source_scope import aliases


def _ordinal_index(value):
    """Resolve bounded source ordinals; unsupported never means all sources."""
    if value.isascii() and value.isdecimal():
        number = int(value)
    else:
        digits = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
                  '六': 6, '七': 7, '八': 8, '九': 9}
        if value in digits:
            number = digits[value]
        elif re.fullmatch(r'[一二两三四五六七八九]?十[一二三四五六七八九]?', value):
            left, right = value.split('十')
            number = digits.get(left, 1) * 10 + digits.get(right, 0)
        else:
            return None
    return number - 1 if 1 <= number <= 99 else None


def source_ordinals(message):
    """The existing source-selector grammar; unsupported values stay explicit."""
    return tuple(re.findall(r'第([^\s，。；;：:\n]{1,12}?)(?:套|条|个)', message))


@dataclass(frozen=True)
class SourceSelectorFrame:
    """Original read-act occurrences, not identifiers or execution authority."""
    selectors: tuple[tuple[str, tuple[int, int]], ...]
    question_span: tuple[int, int]


def anaphoric_source_question(quote):
    return bool(re.match(r'^\s*(?:它(?:的)?|该(?:广告|房源)|这(?:一)?(?:套|条)(?:广告|房源)?)', quote))


def original_source_selector_prefix(message, question_span, *, include_previous=True):
    """Exact adjacent frame text, including noncurrent/denied prefixes.

    Presence is not permission: callers must not discard an invalid frame and
    fall back to a broader quote-only selector.
    """
    from api.domain.requirement_semantics import assertion_sentence_scopes

    scopes = tuple(assertion_sentence_scopes(message))
    index = next((i for i, (a, b) in enumerate(scopes)
        if a <= question_span[0] < question_span[1] <= b), None)
    if index is None:
        return ''
    low, _ = scopes[index]
    if not message[low:question_span[0]].strip():
        if index == 0 or not include_previous:
            return ''
        low = scopes[index - 1][0]
    return message[low:question_span[0]]


_CURRENT_SOURCE_READ = re.compile(r'^\s*(?:(?:请|請|先|只|仅|僅|就|帮我|给我|給我|现在|这次|这轮|也)\s*)*'
    r'(?:看|读|核对|核查|查看|读取|对照|解释|解釋)')


def _source_carrier_requested(quote):
    read = _CURRENT_SOURCE_READ.match(quote)
    return source_consultation_requested(quote) or bool(read
        and read.group().endswith(('解释', '解釋')) and source_ordinals(quote)
        and re.search(r'广告|廣告|房源', quote))


def embedded_source_selector(message, question_span):
    """Selector presence only; even denied/quoted occurrences have no authority."""
    quoted = message[slice(*question_span)]
    colon = re.search(r'[：:]', quoted)
    if colon is not None:
        carrier = quoted[:colon.end()]
        if _CURRENT_SOURCE_READ.match(carrier) and len(source_ordinals(carrier)) == 1:
            return carrier, (question_span[0], question_span[0] + len(carrier))
    return None


def original_source_selector_frame(message, question_span):
    """A singular source question can borrow its immediately owned read frame.

    No whole-message selector union: only its own prefix or the immediately
    preceding strong sentence is considered. Unknown intervening assertions
    and topic changes fail closed. Existing denial/provenance checks own every
    original occurrence; a restrictive sibling never supplies a read selector.
    """
    from api.domain.rental_followthrough import (
        denied_task_execution_occurrence,
        owned_task_request_scopes,
    )
    from api.domain.rental_selection import current_user_request_occurrence
    from api.domain.rental_user_choices import unquoted_occurrence
    # Closed current imperative lead, as in the existing source comparison
    # parser. Future/past/report prefixes cannot be skipped to find a verb.
    current_read = _CURRENT_SOURCE_READ
    # A model can retain the complete read-selector carrier INSIDE its quote,
    # not only author a question after that carrier. Keep original offsets and
    # prove the same current imperative; never skip an unknown/foreign prefix.
    embedded = embedded_source_selector(message, question_span)
    if embedded is not None:
        carrier, carrier_span = embedded
        if (_source_carrier_requested(carrier)
                and unquoted_occurrence(message, carrier_span[0], carrier_span[0] + 1)
                and any(start <= carrier_span[0] < carrier_span[1] <= start + len(text)
                    and current_read.match(text) for text, start in owned_task_request_scopes(message))
                and current_user_request_occurrence(message, carrier, carrier_span, personal_execution=False)
                and not denied_task_execution_occurrence(message, carrier_span)):
            return SourceSelectorFrame(((carrier, carrier_span),),
                (carrier_span[1], question_span[1]))
    prefix = original_source_selector_prefix(message, question_span)
    low = question_span[0] - len(prefix)
    selectors = []
    for clause in re.finditer(r'[^，,。；;！!?？\n]+', prefix):
        raw = clause.group()
        start = low + clause.start() + len(raw) - len(raw.lstrip())
        quote = raw.strip()
        span = (start, start + len(quote))
        if not quote:
            continue
        if not current_user_request_occurrence(message, quote, span, personal_execution=False):
            return None
        if denied_task_execution_occurrence(message, span):
            continue
        if not (current_read.match(quote) and source_ordinals(quote)
                and _source_carrier_requested(quote)):
            return None
        selectors.append((quote, span))
    return SourceSelectorFrame(tuple(selectors), tuple(question_span)) if selectors else None


def consultation_ids(tools):
    if getattr(tools, 'task_protocol', False):
        purpose = tools.task_state.purpose if tools.task_state else None
        allowed = {str(key): key for key in tools.historical_listing_ids}
        return tuple(dict.fromkeys(allowed[key] for goal in purpose.goals
            if goal.kind == 'source_inspection' for key in goal.listing_ids if key in allowed)) if purpose else ()
    owned = getattr(tools, 'historical_listing_ids', set())
    baseline = [key for key in getattr(tools, 'baseline_listing_ids', ()) if key in owned]
    ordered = tuple(dict.fromkeys((*baseline, *sorted(owned, key=str))))
    message = '。'.join(source_consultation_clauses(tools.message))
    return literal_source_ids(message, ordered, getattr(tools, 'source_consultation_refs', ()))


def original_source_explanation_question(message, quote, span):
    """One complete owned question/frame, never model IDs or history union.

    Split explanation predicates may occupy the same original question. A
    source-content conditional response may follow that question immediately;
    no unrelated intervening sentence or rental-world condition is skipped.
    """
    from api.domain.rental_followthrough import (
        _CONDITIONAL_MARKER,
        _conditional_response_scopes,
        _source_content_condition,
        current_response_occurrence,
        valid_response_request_quote,
    )
    from api.domain.requirement_semantics import assertion_sentence_scopes

    if current_response_occurrence(message, quote, span) is None:
        return None
    scopes = tuple(assertion_sentence_scopes(message))
    index = next((i for i, (a, b) in enumerate(scopes) if a <= span[0] < span[1] <= b), None)
    if index is None:
        return None
    for start, consequent, end, _ in _conditional_response_scopes(message):
        if not (scopes[index][0] <= start < consequent <= span[0] < span[1] <= end):
            continue
        marker = _CONDITIONAL_MARKER.match(message, start)
        condition = re.split(r'[，,]', message[marker.end():consequent], maxsplit=1)[0]
        if not _source_content_condition(condition, message, start) or index == 0:
            return None
        index -= 1
        break
    low, high = scopes[index]
    raw = message[low:high]
    low += len(raw) - len(raw.lstrip())
    high -= len(raw) - len(raw.rstrip())
    question = message[low:high]
    if (not question.endswith(('?', '？'))
            or not valid_response_request_quote(question, message, span=(low, high))
            or original_source_selector_frame(message, (low, high)) is None):
        return None
    return question, (low, high)


def source_explanation_delivery_complete(answer, tools, goal):
    """Canonical source-question coverage, not a retained-fit explanation.

    A detail call alone or arbitrary authored prose cannot satisfy this proof.
    It consumes the exact original frame and the existing complete source
    question/facet renderer and its actual owned citations.
    """
    from api.domain.rental_followthrough import known_unknown_separation_quote
    from api.domain.rental_source_questions import (
        complete_source_content_response_topics,
        complete_source_question_projection,
        requested_source_questions,
    )
    from api.services.rental_source_facet_delivery import source_facet_delivery_complete
    from api.services.rental_source_question_scope import source_presentation_coverage
    from api.services.rental_task_lifecycle import _selected_source_scope

    if (goal.kind != 'explanation' or goal.actor != 'current_user'
            or goal.modality != 'request'):
        return False
    from api.domain.rental_followthrough import (
        current_response_occurrence,
        source_content_response_occurrences,
    )

    presentation = source_presentation_coverage(tools.message, tools.task_state,
        source_refs=tools.source_consultation_refs)
    # An accepted quote is a current original-occurrence pointer, not a
    # whole-question coverage claim. Map its exact span only to the consequent
    # of this same-source envelope; the ENTIRE envelope must still be covered.
    # Reuse the exact same-source, current full-envelope presentation proof.
    # Ownership alone is not renderer coverage: require the closed predicate
    # and complete fee-object list, never just a topic in its antecedent.
    pointer = current_response_occurrence(tools.message, goal.quote, goal.span)
    if pointer is None:
        return False
    # The full original quote above owns the request. Presentation strips
    # final delimiters only; those delimiters are not semantic coverage.
    pointer_start = goal.span[0] + len(goal.quote) - len(goal.quote.lstrip())
    pointer_end = goal.span[0] + len(goal.quote.rstrip(' \t\r\n。；;.!！'))
    content = next((item for item in source_content_response_occurrences(tools.message)
        if item.span in presentation.content_response_spans
        and ((pointer_start, pointer_end) == item.span
            or item.span[1] - len(item.consequent) <= pointer_start
                < pointer_end <= item.span[1])), None)
    topics = set(complete_source_content_response_topics(content)) if content else set()
    if not topics:
        framed = original_source_explanation_question(tools.message, goal.quote, goal.span)
        if framed is None:
            return False
        topics = set(complete_source_question_projection(framed[0]))
        if (not complete_source_question_projection(goal.quote)
                and not known_unknown_separation_quote(goal.quote)):
            return False
    covered = set(requested_source_questions(tools.task_state,
        request_quotes=presentation.quotes))
    # No recognized/rendered question is NOT a complete explanation. The
    # existing no-question validator deliberately returns True for other uses.
    if (not topics or not topics <= covered
            or not is_canonical_source_consultation(answer, tools)
            or not source_facet_delivery_complete(answer, tools)
            or not source_question_delivery_complete(answer, tools)):
        return False
    try:
        selected = set(_selected_source_scope(tools, goal))
    except ValueError as exc:
        if str(exc) != 'TASK.SOURCE_SCOPE_NOT_BOUND':
            raise
        return False
    actual = {str(key) for citation in answer.citations
        for key in tools.source_listing_ids.get(citation, ())}
    return bool(selected and selected == set(goal.listing_ids)
        and selected <= actual and selected <= set(map(str, answer.listing_ids)))


def source_name_matches(message, ordered, refs):
    """Existing exact/longest alias matches; no selector or read authority."""
    matches = []
    for ref in refs:
        key = next((key for key in ordered if str(key) == ref.get('listing_id')), None)
        if key is not None:
            for name in aliases(SimpleNamespace(title=ref.get('title', ''),
                    address=ref.get('displayed_name', ''))):
                matches.extend((match.start(), match.end(), key)
                    for match in re.finditer(re.escape(name), message, re.IGNORECASE))
    # A shared name is not permission to read all matching ads. Longer exact
    # names may disambiguate their own contained aliases, never arbitrary IDs.
    matches = [match for match in matches if not any(
        other[0] <= match[0] and match[1] <= other[1]
        and other[1] - other[0] > match[1] - match[0] for other in matches)]
    return tuple(matches)


def literal_source_ids(message, ordered, source_refs):
    """Canonical selector only, not speech-act or source-read authority.

    Legacy callers first prove their read clauses; V2 callers first prove the
    complete original current act/frame. Do not rerun a topic parser over an
    already proved V2 frame and silently discard its FIRST/SECOND carrier.
    """
    refs, scope = scoped_source_refs(message, source_refs)
    if scope.latest or scope.role or scope.hidden or scope.ambiguous:
        scoped_ids = {ref.get('listing_id') for ref in refs}
        by_id = {str(key): key for key in ordered}
        ordered = tuple(dict.fromkeys(by_id[ref['listing_id']] for ref in refs
            if ref.get('listing_id') in scoped_ids and ref.get('listing_id') in by_id))
    ordinals = source_ordinals(message)
    if ordinals:
        chosen = tuple(dict.fromkeys(_ordinal_index(value) for value in ordinals))
        return (tuple(ordered[index] for index in chosen)
                if len(chosen) <= 3 and all(index is not None and index < len(ordered) for index in chosen)
                else ())
    matches = source_name_matches(message, ordered, refs)
    if any(len({key for start, end, key in matches if (start, end) == match[:2]}) > 1
            for match in matches):
        return ()
    named = {key for _, _, key in matches}
    if named:
        if len(named) > 1 and re.search(r'[这那](?:一)?(?:套|条|个)|只(?:看|核对|读)', message):
            return ()
        return tuple(key for key in ordered if key in named)[:3]
    if re.search(r'[这那](?:一)?(?:套|条|个)|\b(?:this|that) one\b', message, re.IGNORECASE):
        return ordered if scope.role and len(ordered) == 1 else ()  # Only the explicitly qualified unique role binds.
    if scope.latest or scope.role or scope.history:
        return ordered[:3]
    narrowed = re.search(r'(?:只看|只核对|只读|核对|查看)(?:一下)?\s*([^，。；;：:\n]{1,80})(?:广告|房源)', message)
    disclosed_scope = (r'(?:已展示|已显示|已列出|上面|前面|之前|刚才|旧|所有|全部|这些|的|\s)+'
        r'|(?:这次|本次|这轮|本轮)?(?:实际)?(?:看到|展示|列出)的')
    if narrowed and not re.fullmatch(disclosed_scope, narrowed.group(1)):
        return ()
    return ordered[:3]


def consultation_allowed(tools, *, search_paused=None):
    if getattr(tools, 'task_protocol', False):
        return bool(consultation_ids(tools) and not tools.context_reset)
    if search_paused is None:
        search_paused = getattr(tools, 'search_paused', rental_search_control(tools.message) == 'pause')
    return bool(search_paused and source_consultation_requested(tools.message)
                and consultation_ids(tools) and not getattr(tools, 'context_reset', False))


def consultation_calls(tools, *, attempted_ids=(), tools_remaining, seconds_remaining, search_paused):
    if (not consultation_allowed(tools, search_paused=search_paused)
            or tools_remaining <= 0 or seconds_remaining < .5):
        return ()
    attempted = set(attempted_ids)
    return tuple(ReadHome(tool='listings.detail', listing_id=key)
                 for key in consultation_ids(tools) if key not in attempted)[:tools_remaining]


def consultation_scope_clarification(tools, *, search_paused):
    if (search_paused and source_consultation_requested(tools.message)
            and not consultation_ids(tools)
            and not getattr(tools, 'context_reset', False)):
        chinese = chinese_response(tools)
        _, scope = scoped_source_refs('。'.join(source_consultation_clauses(tools.message)),
            getattr(tools, 'source_consultation_refs', ()))
        if scope.latest or scope.role or scope.hidden or scope.ambiguous:
            return AgentStep(action='answer', intent='ask', reply=(
                '找房仍暂停。在你指定的上一条回答及展示范围内，没有可直接核对的对应广告来源。我不会改读更早、未展示或其他类别的广告；你可以明确广告名称或重新指定范围。' if chinese else
                'Search remains paused. No advertisement is bound to the answer and presentation scope you requested. I will not substitute older, undisclosed or differently presented ads; please identify a title or clarify the scope.'))
        return AgentStep(action='answer', intent='ask', reply=(
            '找房仍暂停。你要核对哪一条已展示广告？请说序号或广告名称，我不会把其他广告一并读取。' if chinese else
            'Search remains paused. Which displayed advertisement should I inspect? Give its number or title; I will not read unrelated ads.'))
    return None


def _read_sources(tools, *, listing_ids=None):
    result = getattr(tools, 'search_result', None)
    if result is None or tools.search_identity != state_identity(tools.state):
        return []
    catalog = getattr(getattr(result, 'projection', None), 'catalog_revision', None)
    if not catalog:
        return []
    rows = {row.listing_id: row for row in result.listings}
    found = []
    for key in consultation_ids(tools) if listing_ids is None else listing_ids:
        row = rows.get(key)
        if (row is None or key not in tools.observed_listing_ids
                or not getattr(row, 'observation_id', None)
                or getattr(row, 'is_active', True) is False
                or getattr(row, 'is_latest_observation', True) is False):
            continue
        for handle, source in tools.observations.items():
            binding = source.get('binding', {})
            listing = source.get('listing', {})
            if (tools.sources.get(handle, {}).get('tool') == 'listings.detail'
                    and source.get('tool') == 'listings.detail' and source.get('status') == 'succeeded'
                    and source.get('catalog_revision') == catalog
                    and str(listing.get('listing_id')) == str(key)
                    and str(listing.get('observation_id')) == str(row.observation_id)
                    and key in tools.source_listing_ids.get(handle, set())
                    and (binding.get('task_id') is None or binding['task_id'] == str(getattr(tools, 'task_id', '')))):
                found.append((row, handle))
                break
    return found


def original_text_requested(tools):
    if getattr(tools, 'task_protocol', False):
        return bool(tools.task_state.purpose and any(goal.original_text
            for goal in tools.task_state.purpose.goals if goal.kind == 'source_inspection'))
    for clause in source_consultation_clauses(getattr(tools, 'message', '')):
        if re.search(r'(?:不要|不用|不需要|别|无需)(?!只).{0,12}原文|\b(?:do not|don\x27t|never)\b(?!\s+just\b).{0,35}\b(?:original|verbatim)\b',
                clause, re.IGNORECASE):
            continue
        if (re.search(r'核对|核查|查看|读取|看|读|给我|給我|\b(?:read|show|inspect|check)\b', clause, re.IGNORECASE)
                and re.search(r'原文|\b(?:original|verbatim)\b|\b(?:ad(?:vertisement)?|source)\s+text\b',
                    clause, re.IGNORECASE)):
            return True
    return False


def source_consultation_quote(tools, *, search_paused=None):
    if not consultation_allowed(tools, search_paused=search_paused):
        return None
    sources = _read_sources(tools)
    if not sources:
        return None
    chinese = chinese_response(tools)
    from api.domain.rental_source_questions import requested_source_questions
    from api.services.rental_source_question_scope import source_presentation_coverage
    presentation = source_presentation_coverage(tools.message, getattr(tools, 'task_state', None),
        source_refs=getattr(tools, 'source_consultation_refs', ()))
    questions = requested_source_questions(getattr(tools, 'task_state', None),
        request_quotes=presentation.quotes)
    omit_travel = not original_text_requested(tools)
    reply = ('找房仍暂停。以下是本轮实际读取的已展示广告原文节选；仅核对广告报价与限制，不推定双人月租、费用、计价周期或当前空房，也不作适合推荐。交通描述仅为广告说法，未经通勤测量。\n' if chinese else
        'Search remains paused. These are verbatim excerpts of displayed advertisements actually read this turn, not suitability recommendations or confirmation of party rent, fees, period or vacancy. Any travel description is an unmeasured advertisement claim.\n')
    if getattr(tools, 'task_protocol', False) and not tools.search_paused:
        reply = reply.replace('找房仍暂停。', '本轮只核对已有来源。', 1).replace('Search remains paused.', 'Only existing sources are inspected.', 1)
    if questions:
        reply = reply.replace('仅核对广告报价与限制，不推定双人月租、费用、计价周期或当前空房，也不作适合推荐。',
            '下方分开说明原文已有依据与未知项；广告本身不确认入住资格、最终费用或当前空房，也不作适合推荐。')
    from api.services.rental_source_quotation import (
        excerpt_occurrences,
        issue_source_quotations,
    )
    quotations = []
    for index, (row, handle) in enumerate(sources, 1):
        reply += f'\n{index}. '
        for field, limit in (('title', 160), ('description', 700)):
            if 'source_context' in questions:
                continue  # Complete fields are quoted once by the QA renderer.
            excerpt = _excerpt(getattr(row, field), limit, omit_unmeasured_travel=omit_travel)
            quotations.extend(excerpt_occurrences(excerpt, row, handle, field, len(reply)))
            reply += excerpt + '\n'
        if questions:
            from api.services.rental_source_question_delivery import (
                source_question_text,
            )
            explanation, additional_quotes = source_question_text(row, handle, questions,
                chinese=chinese, reply_start=len(reply),
                decision=getattr(row, 'candidate_assessment', None))
            reply += explanation
            quotations.extend(additional_quotes)
    from api.services.rental_advice_comparison import comparison_text
    from api.services.rental_requested_source_facets import requested_source_facets
    from api.services.rental_source_facet_delivery import (
        issue_source_facet_delivery,
        shift_facet_deliveries,
    )
    facet_deliveries, facet_quotes, facet_offset = [], [], len(reply)
    if requested_source_facets(tools.message, task_state=getattr(tools, 'task_state', None)):
        from api.services.rental_progressive_gate import decision_for
        entries = [(row, decision_for(row, tools), handle, None, None) for row, handle in sources]
        reply += comparison_text(entries, chinese=chinese, state=tools.state, purpose='owned',
            source_facet_requests=requested_source_facets(tools.message, task_state=getattr(tools, 'task_state', None)), source_facets_only=True,
            quotation_occurrences=facet_quotes, facet_deliveries=facet_deliveries,
            labels=tuple(f'广告来源{i+1}' if chinese else f'Advertisement source {i+1}' for i in range(len(entries))))
        from dataclasses import replace
        quotations.extend(replace(item, reply_start=item.reply_start + facet_offset,
            reply_end=item.reply_end + facet_offset) for item in facet_quotes)
    if presentation.pending_response_quotes:
        reply += ('\n你另外要求的说明本轮尚未答复，以上原文节选不能替代完整回答。\n' if chinese else
            '\nThe additional explanation you requested remains unanswered this turn; the excerpts above are not a complete answer.\n')
    missing = len(consultation_ids(tools)) - len(sources)
    if missing:
        reply += (f'另有{missing}条已展示广告本轮未读成，不能据此断言其价格或费用。' if chinese else
                  f'{missing} other displayed advertisements were not successfully read; their prices and fees remain unverified.')
    receipt = getattr(tools, 'unresolved_update_receipt', None)
    refs = ()
    if receipt is not None:
        offset = len(reply) + 1
        reply += '\n' + receipt.reply
        refs = tuple(ref.model_copy(update={
            'reply_start': ref.reply_start + offset, 'reply_end': ref.reply_end + offset})
            for ref in receipt.travel_references)
    limit = next(item.max_length for item in AgentStep.model_fields['reply'].metadata
        if getattr(item, 'max_length', None) is not None)
    if len(reply) > limit:
        from api.services.rental_advice_delivery import AdvicePresentationLimit
        raise AdvicePresentationLimit('ANSWER.SOURCE_PRESENTATION_LIMIT')
    answer = AgentStep(action='answer', intent='preview', reply=reply,
        travel_references=refs,
        listing_ids=tuple(row.listing_id for row, _ in sources),
        citations=tuple(dict.fromkeys(handle for _, handle in sources)))
    issue_source_quotations(answer, tools, quotations)
    return issue_source_facet_delivery(answer, tools, shift_facet_deliveries(facet_deliveries, facet_offset),
        scope_ids=tuple(row.listing_id for row, _ in sources))


def is_canonical_source_consultation(answer, tools):
    if (not isinstance(answer, (AgentStep, FinalAnswer))
            or getattr(answer, 'action', 'answer') != 'answer' or getattr(answer, 'calls', ())):
        return False
    from api.services.rental_advice_delivery import AdvicePresentationLimit
    try:
        canonical = source_consultation_quote(tools)
    except AdvicePresentationLimit:
        return False
    if canonical is not None and getattr(tools, 'task_protocol', None) == 'rental-task-context-v2':
        from api.services.rental_completion import compose_task_auxiliaries
        canonical = compose_task_auxiliaries(canonical, tools)
    return canonical is not None and answer.model_dump(exclude={'action', 'calls'}) == canonical.model_dump(exclude={'action', 'calls'})


def original_quotation_spans(answer, tools):
    """Attest only exact original excerpts from successfully read owned sources.

    These are attributed advertisement words, not provider measurements. A
    forged payload, foreign observation, appended prose or changed quote has
    no quotation authority. No receipt/header outside these spans is covered.
    """
    if not original_text_requested(tools) or not is_canonical_source_consultation(answer, tools):
        return ()
    from api.services.rental_source_quotation import source_quotation_occurrences
    # Preserve the legacy original-block view for source-name attribution.
    # The common final validator still consumes exact field/piece occurrences.
    # Only already-attested SAME-source pieces with whitespace-only gaps may
    # coalesce; ordinals, headers, new numbers or another source never enter.
    spans, previous = [], None
    for item in sorted(source_quotation_occurrences(answer, tools), key=lambda item: item.reply_start):
        identity = (item.listing_id, item.observation_id, item.source)
        if (spans and identity == previous
                and answer.reply[spans[-1][1]:item.reply_start].isspace()):
            start = spans[-1][0]
            spans[-1] = (start, item.reply_end, answer.reply[start:item.reply_end])
        else:
            spans.append((item.reply_start, item.reply_end, item.text))
        previous = identity
    return tuple(spans)


def validate_consultation_delivery(answer, tools):
    if not consultation_allowed(tools):
        return
    if is_source_presentation_limit_receipt(answer, tools):
        return
    succeeded = _read_sources(tools)
    if not succeeded:
        return
    covered = set().union(*(tools.source_listing_ids.get(handle, set()) for handle in answer.citations))
    if not {row.listing_id for row, _ in succeeded} <= (set(answer.listing_ids) & covered):
        raise ValueError('ANSWER.SOURCE_CONSULTATION_NOT_DELIVERED: answer from the successfully read owned advertisements; do not claim the sources are unavailable')
    if original_text_requested(tools) and not is_canonical_source_consultation(answer, tools):
        raise ValueError('ANSWER.SOURCE_ORIGINAL_NOT_VERBATIM')
    if not source_question_delivery_complete(answer, tools):
        from api.services.rental_source_question_scope import (
            source_presentation_coverage,
        )
        pending = source_presentation_coverage(tools.message, getattr(tools, 'task_state', None),
            source_refs=getattr(tools, 'source_consultation_refs', ())).pending_response_quotes
        # A truthful canonical partial receipt is valid output, never complete
        # delivery. Authored prose, missing source or omitted receipt cannot
        # acquire this exception; the finalizer still records the missing goal.
        if not (pending and is_canonical_source_consultation(answer, tools)):
            raise ValueError('ANSWER.SOURCE_QUESTION_NOT_DELIVERED')


def is_source_presentation_limit_receipt(answer, tools):
    state = getattr(tools, 'task_state', None)
    if (state is None or 'ANSWER.SOURCE_PRESENTATION_LIMIT' not in state.execution_blockers
            or answer.listing_ids or answer.citations or getattr(answer, 'calls', ())):
        return False
    from api.services.rental_completion import blocked_answer, compose_task_auxiliaries
    expected = compose_task_auxiliaries(blocked_answer(tools, 'ANSWER.SOURCE_PRESENTATION_LIMIT'), tools)
    return answer.model_dump(exclude={'action', 'calls'}) == expected.model_dump(exclude={'action', 'calls'})


def source_question_delivery_complete(answer, tools):
    from api.domain.rental_source_questions import requested_source_questions
    from api.services.rental_source_question_scope import source_presentation_coverage
    coverage = source_presentation_coverage(tools.message, getattr(tools, 'task_state', None),
        source_refs=getattr(tools, 'source_consultation_refs', ()))
    if coverage.pending_response_quotes:
        return False
    if not requested_source_questions(getattr(tools, 'task_state', None),
            request_quotes=coverage.quotes):
        return True
    if is_source_presentation_limit_receipt(answer, tools):
        return False
    return is_canonical_source_consultation(answer, tools)


def consultation_failure_answer(tools):
    if not consultation_allowed(tools) or _read_sources(tools):
        return None
    owned = {str(key) for key in consultation_ids(tools)}
    failures = [source for source in tools.observations.values()
        if source.get('tool') == 'listings.detail' and source.get('status') == 'failed'
        and source.get('listing_id') in owned]
    if not failures:
        return None
    codes = sorted({source.get('code', 'DETAIL.READ_FAILED') for source in failures})
    # Registered error codes only, never provider payloads or exception details.
    codes = [code for code in codes if re.fullmatch(r'[A-Z][A-Z0-9_.]{0,95}', code)]
    reason = ', '.join(codes) or 'DETAIL.READ_FAILED'
    chinese = chinese_response(tools)
    return AgentStep(action='answer', reply=(
        f'找房仍暂停。本轮实际尝试读取{len(failures)}条已展示广告，但读取失败（{reason}）。本轮未核实报价与费用，不能据此确认双人总月租、水电或当前空房；没有执行新搜索或路线查询。' if chinese else
        f'Search remains paused. {len(failures)} displayed-ad reads actually failed ({reason}); party rent, fees and vacancy remain unverified. No new search or route query was executed.'))
