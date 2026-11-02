"""Asked source-facet completeness, separate from quotation and measurement.

Canonical renderers issue a request-local typed material manifest. The final
validator recomputes the same source/room/equipment ledger and requires every
known policy range to be covered by THAT source's exact quotation occurrences,
plus the actual generated fact/unknown regions. A valid quote alone is not a
complete answer. This internal contract grants no execution or matching rights.
"""
from dataclasses import dataclass, replace

from api.domain.rental_room_facets import (
    published_room_comparison_facets,
    requested_condition_units,
)
from api.services.rental_requested_source_facets import requested_source_facets
from api.services.rental_source_quotation import (
    _digest,
    _payload,
    _proof_context,
    current_source_binding,
    source_quotation_occurrences,
)


@dataclass(frozen=True)
class SourceFacetDeliveryDraft:
    listing_id: str
    observation_id: str
    source: str
    feature: str
    offer_room: str | None
    material_sha256: str
    region_texts: tuple[str, ...]
    unknown_region_texts: tuple[str, ...] = ()
    reply_regions: tuple[tuple[int, int, str], ...] = ()


@dataclass(frozen=True)
class _Manifest:
    payload_sha256: str
    context_sha256: str
    source_sha256: str
    scope_ids: tuple[str, ...]
    drafts: tuple[SourceFacetDeliveryDraft, ...]


def material_requests(tools, owner_tools=None):
    # Other already-typed room facts have no parallel equipment-policy unit.
    # They retain their existing source/feature contracts, not a new exemption.
    return tuple(request for request in requested_source_facets(
        getattr(owner_tools or tools, 'message', ''), task_state=getattr(owner_tools or tools, 'task_state', None)) if request.feature == 'air_conditioning')


def facet_delivery_draft(entry, facet, *, offer_room, region_texts, unknown_region_texts=()):
    row, _, source, *_ = entry
    return SourceFacetDeliveryDraft(str(getattr(row, 'listing_id', '')),
        str(getattr(row, 'observation_id', '')), source, facet.feature,
        offer_room, _digest(facet), tuple(region_texts), tuple(unknown_region_texts))


def position_facet_deliveries(drafts, positions):
    """Resolve only line occurrences emitted by the owning typed renderer."""
    result = []
    for draft in drafts:
        regions = tuple((positions[text], positions[text] + len(text), text)
            for text in draft.region_texts if text in positions)
        result.append(replace(draft, reply_regions=regions))
    return tuple(result)


def shift_facet_deliveries(drafts, offset):
    return tuple(replace(draft, reply_regions=tuple((start + offset, end + offset, text)
        for start, end, text in draft.reply_regions)) for draft in drafts)


def _snapshot(drafts, tools):
    from api.services.rental_progressive_gate import decision_for
    rows = {str(row.listing_id): row for row in getattr(getattr(tools, 'search_result', None), 'listings', ())}
    result = []
    for draft in drafts:
        if not isinstance(draft, SourceFacetDeliveryDraft):
            return None
        row = rows.get(draft.listing_id)
        if row is None or str(row.observation_id) != draft.observation_id:
            return None
        binding = current_source_binding(row, draft.source, tools)
        facet = next((facet for facet in published_room_comparison_facets(row, decision=decision_for(row, tools), offer_room=draft.offer_room)
            if facet.feature == draft.feature), None)
        if binding is None or facet is None or _digest(facet) != draft.material_sha256:
            return None
        result.append((draft.listing_id, draft.observation_id, binding, facet))
    return _digest(result)


def _range_covered(start, end, intervals):
    cursor = start
    for left, right in sorted(intervals):
        if left > cursor:
            break
        cursor = max(cursor, right)
        if cursor >= end:
            return True
    return False


def _complete(answer, tools, drafts, scope_ids, *, owner_tools=None):
    requests = material_requests(tools, owner_tools)
    required = {(key, request.feature) for key in scope_ids for request in requests}
    if not required or {(draft.listing_id, draft.feature) for draft in drafts} != required:
        return False
    quotations = source_quotation_occurrences(answer, tools, owner_tools=owner_tools)
    from api.services.rental_progressive_gate import decision_for
    rows = {str(row.listing_id): row for row in tools.search_result.listings}
    for draft in drafts:
        if not draft.region_texts or len(draft.reply_regions) != len(draft.region_texts):
            return False
        if any(type(start) is not int or type(end) is not int
                or not 0 <= start < end <= len(answer.reply)
                or answer.reply[start:end] != text for start, end, text in draft.reply_regions):
            return False
        facet = next(facet for facet in published_room_comparison_facets(rows[draft.listing_id], decision=decision_for(rows[draft.listing_id], tools), offer_room=draft.offer_room)
            if facet.feature == draft.feature)
        if ((facet.unknown_usage_aspects or facet.status in {'unknown', 'conflict'})
                and (not draft.unknown_region_texts
                    or not set(draft.unknown_region_texts) <= set(draft.region_texts))):
            return False
        from api.services.rental_source_price_delivery import (
            PRICE_APPLICABILITY_UNKNOWN,
            source_price_diagnostic_units,
        )
        row = rows[draft.listing_id]
        price_units = source_price_diagnostic_units(row, decision_for(row, tools))
        if price_units and not any(any(disclaimer in text for disclaimer in PRICE_APPLICABILITY_UNKNOWN)
                for _, _, text in draft.reply_regions):
            return False
        for unit in (*requested_condition_units(facet, offer_room=draft.offer_room), *price_units):
            intervals = [(item.source_start, item.source_end) for item in quotations
                if (item.listing_id, item.observation_id, item.source, item.field)
                    == (draft.listing_id, draft.observation_id, draft.source, unit.field)
                and any(start <= item.reply_start < item.reply_end <= end
                    for start, end, _ in draft.reply_regions)]
            if not _range_covered(*unit.span, intervals):
                return False
    return True


def issue_source_facet_delivery(answer, tools, drafts, *, scope_ids, owner_tools=None):
    """Called only by canonical source renderers, never by model input."""
    if not material_requests(tools, owner_tools):
        return answer
    drafts, scope_ids = tuple(drafts), tuple(dict.fromkeys(map(str, scope_ids)))
    snapshot = _snapshot(drafts, tools)
    if (snapshot is None or not _complete(answer, tools, drafts, scope_ids, owner_tools=owner_tools)
            or getattr(answer, 'calls', ()) or getattr(answer, 'action', 'answer') != 'answer'):
        return answer
    ledger = getattr(tools, '_source_facet_delivery_manifests', None)
    if ledger is None:
        ledger = tools._source_facet_delivery_manifests = {}
    key = _payload(answer)
    ledger[key] = _Manifest(key, _proof_context(tools, owner_tools), snapshot, scope_ids, drafts)
    while len(ledger) > 16:
        del ledger[next(iter(ledger))]
    return answer


def source_facet_delivery_complete(answer, tools, *, owner_tools=None):
    if not material_requests(tools, owner_tools):
        return True
    manifest = getattr(tools, '_source_facet_delivery_manifests', {}).get(_payload(answer))
    return bool(isinstance(manifest, _Manifest)
        and manifest.payload_sha256 == _payload(answer)
        and manifest.context_sha256 == _proof_context(tools, owner_tools)
        and manifest.source_sha256 == _snapshot(manifest.drafts, tools)
        and _complete(answer, tools, manifest.drafts, manifest.scope_ids, owner_tools=owner_tools))


def validate_source_facet_delivery(answer, tools, *, owner_tools=None):
    if not material_requests(tools, owner_tools):
        return
    # A source-free intake/explicit incomplete receipt is not a claim that
    # source facts were delivered. It never earns a complete manifest.
    has_read_scope = bool(answer.listing_ids or any(
        tools.sources.get(handle, {}).get('tool') in {'listings.search', 'listings.detail'}
        for handle in answer.citations))
    if has_read_scope and not source_facet_delivery_complete(answer, tools, owner_tools=owner_tools):
        raise ValueError('ANSWER.SOURCE_FACET_DELIVERY_INCOMPLETE')


def source_facet_delivery_report(answer, tools):
    """Internal event data; source-material delivery is not overall business fit."""
    if not material_requests(tools):
        return {'requested': False, 'material_delivery_complete': False,
            'all_requested_facts_known': False}
    view, owner = tools, None
    if not source_facet_delivery_complete(answer, view):
        historical = getattr(getattr(tools, 'retained_response_evidence', None), 'view', None)
        if historical is not None and source_facet_delivery_complete(answer, historical, owner_tools=tools):
            view, owner = historical, tools
    complete = source_facet_delivery_complete(answer, view, owner_tools=owner)
    unknown = []
    if complete:
        manifest = view._source_facet_delivery_manifests[_payload(answer)]
        unknown = [(draft.listing_id, draft.feature) for draft in manifest.drafts
            if draft.unknown_region_texts]
    return {'requested': True, 'material_delivery_complete': complete,
        'all_requested_facts_known': complete and not unknown,
        'unknown_source_facets': [{'listing_id': key, 'feature': feature} for key, feature in unknown]}


def carry_source_facet_delivery(before, after, tools):
    manifest = getattr(tools, '_source_facet_delivery_manifests', {}).get(_payload(before))
    if isinstance(manifest, _Manifest) and source_facet_delivery_complete(before, tools):
        issue_source_facet_delivery(after, tools, manifest.drafts, scope_ids=manifest.scope_ids)
    return after
