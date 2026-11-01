"""Canonical verbatim current-ad examples, never normalized rental claims."""
import re

from api.commute.claim_context import travel_assertion_context
from api.domain.conversation_agent import AgentStep, FinalAnswer
from api.domain.conversation_language import chinese_response
from api.domain.preference_identity import state_identity
from api.domain.rental_followthrough import (
    rental_search_control,
    source_consultation_requested,
)
from api.domain.rental_readiness import explicit_ad_browsing


def _excerpt(text, limit, *, omit_unmeasured_travel=True):
    # Ad-reported travel durations are not measured routes. Use the same
    # contextual distinction as route validation: aircon/cooking time limits
    # are source restrictions, not travel merely because they contain hours.
    parts = re.split(r'([，,](?!\d{3}(?:\D|$))|[。；;\n⸻•✔])', text or '')
    pieces = [''.join(parts[i:i+2]) for i in range(0, len(parts), 2)]
    kept, used = [], 0
    for piece in pieces:
        if not piece:
            continue
        if (omit_unmeasured_travel and travel_assertion_context(piece) and re.search(
                r'分钟|分鐘|小时|小時|秒|(?<![A-Za-z])(?:minutes?|mins?|hours?|hrs?|seconds?|secs?)(?![A-Za-z])',
                piece, re.IGNORECASE)):
            continue
        size = len(piece) + bool(kept)
        if used + size <= limit:
            kept.append(piece)
            used += size
    return '\n'.join(kept)


def source_browse(tools, *, listing_ids=None, search_paused=None):
    message = getattr(tools, 'message', '')
    qualified_v2 = getattr(tools, 'task_protocol', None) == 'rental-task-context-v2'
    result = getattr(tools, 'search_result', None)
    allowed = None
    if qualified_v2:
        from api.services.rental_progressive_gate import source_browse_ids
        allowed = source_browse_ids(tools)
        paused = getattr(getattr(tools, 'task_state', None), 'search_paused', True)
        if search_paused is True or paused or not allowed or tools.state.pending_clarifications:
            return None
    else:
        control = rental_search_control(message)
        if search_paused is None:
            search_paused = (getattr(getattr(tools, 'context', None), 'search_paused', False)
                             and control != 'resume')
        if (search_paused or control == 'pause' or not explicit_ad_browsing(message)
                or source_consultation_requested(message)
                or re.search(r'假设|假如|如果|要是|\b(?:if|suppose|hypothetically)\b', message, re.IGNORECASE)
                or getattr(tools, 'search_is_partial', False)
                or tools.state.pending_clarifications or result is None
                or tools.search_identity != state_identity(tools.state)
                or not getattr(getattr(result, 'projection', None), 'catalog_revision', None)):
            return None
    rows = {row.listing_id: row for row in result.listings}
    catalog = result.projection.catalog_revision
    from api.domain.rental_selection import bounded_selection_ids
    requested = (tuple(listing_ids) if listing_ids is not None else
        tuple(key for key in rows if key in allowed)) if qualified_v2 else bounded_selection_ids(
            message, listing_ids if listing_ids else tuple(rows))
    if qualified_v2 and not set(requested) <= allowed:
        return None
    if not requested or len(requested) > 3 or len(set(requested)) != len(requested):
        return None
    citations = []
    for key in requested:
        row = rows.get(key)
        if (row is None or key not in tools.observed_listing_ids
                or getattr(row, 'is_active', True) is False
                or getattr(row, 'is_latest_observation', True) is False
                or not getattr(row, 'observation_id', None)):
            return None
        handles = []
        for handle, ids in tools.source_listing_ids.items():
            source = getattr(tools, 'observations', {}).get(handle, {})
            binding = source.get('binding', {})
            if (key not in ids or tools.sources.get(handle, {}).get('tool') != 'listings.search'
                    or source.get('tool') != 'listings.search' or source.get('status') != 'succeeded'
                    or source.get('catalog_revision') != catalog
                    or (binding.get('task_id') is not None
                        and binding['task_id'] != str(getattr(tools, 'task_id', '')))):
                continue
            exposed = [item for field in ('listings', 'candidate_index', 'exploration_candidates')
                for item in source.get(field, []) if isinstance(item, dict)]
            if not any(str(item.get('listing_id')) == str(key)
                       and str(item.get('observation_id')) == str(row.observation_id) for item in exposed):
                continue
            handles.append(handle)
        handles.sort()
        if not handles:
            return None
        if handles[0] not in citations:
            citations.append(handles[0])
    chinese = chinese_response(tools)
    reply = ('以下仅为本轮已读取的广告原文示例（节选），不是适合你的推荐；价格、人数口径保持原文，不推定计价周期或当前空房。交通描述仅为广告说法，未经通勤测量。\n'
        if chinese else 'Current advertisement text examples (verbatim excerpts), not suitability recommendations. Prices and occupancy retain the source wording; no price period or current vacancy is inferred. Any travel description is an unmeasured advertisement claim.\n')
    for index, key in enumerate(requested, 1):
        row = rows[key]
        reply += f'\n{index}. ' + _excerpt(row.title, 160) + '\n' + _excerpt(row.description, 700) + '\n'
    if qualified_v2:
        from api.services.rental_completion import intake_answer, readiness
        if not readiness(tools).ready:
            # Existing accepted-needs policy chooses one genuinely missing core
            # decision. Browsing itself did not require it or invent a value.
            reply += '\n' + intake_answer(tools).reply
    answer = AgentStep(action='answer', intent='preview', reply=reply,
        listing_ids=requested, citations=tuple(citations))
    if qualified_v2:
        from api.services.rental_completion import compose_task_auxiliaries
        answer = compose_task_auxiliaries(answer, tools)
    return answer


def is_canonical_source_browse(answer, tools):
    if (not isinstance(answer, (AgentStep, FinalAnswer))
            or getattr(answer, 'action', 'answer') != 'answer' or getattr(answer, 'calls', ())):
        return False
    canonical = source_browse(tools, listing_ids=answer.listing_ids)
    return canonical is not None and answer.model_dump(exclude={'action', 'calls'}) == canonical.model_dump(exclude={'action', 'calls'})
