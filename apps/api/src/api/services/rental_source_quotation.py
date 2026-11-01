"""Request-local, server-issued exact source quotations, not route evidence.

Only canonical renderers issue this internal capability. It is not a DTO field,
quote recognizer, intent exemption or measurement reference. Every occurrence
retains its source field and source/reply offsets; compiler transforms may carry
it forward only from an exact previously attested complete payload.
"""
import hashlib
import json
from dataclasses import dataclass


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
        ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def _payload(answer):
    return _digest(answer.model_dump(mode='json', exclude={'action', 'calls'}))


def _context(tools):
    from api.domain.preference_identity import state_identity
    return _digest({
        'identity': state_identity(tools.state),
        'task_purpose': (getattr(getattr(tools, 'task_state', None), 'purpose', None).model_dump(mode='json')
            if getattr(getattr(tools, 'task_state', None), 'purpose', None) is not None else None),
        'search_identity': getattr(tools, 'search_identity', None),
        'catalog': getattr(getattr(getattr(tools, 'search_result', None), 'projection', None), 'catalog_revision', None),
        'owner': {key: getattr(tools, key, None) for key in (
            'user_id', 'task_id', 'run_id', 'message_id', 'message',
            'context_epoch_start_turn', 'context_reset', 'search_paused',
            'search_is_partial', 'historical_listing_ids', 'baseline_listing_ids',
            'source_consultation_refs', 'automatic_choice_scope')},
    })


@dataclass(frozen=True)
class SourceQuotationOccurrence:
    listing_id: str
    observation_id: str
    source: str
    field: str
    source_start: int
    source_end: int
    text: str
    reply_start: int
    reply_end: int
    field_sha256: str


@dataclass(frozen=True)
class _Attestation:
    payload_sha256: str
    context_sha256: str
    source_sha256: str
    occurrences: tuple[SourceQuotationOccurrence, ...]


def _field(row, field):
    if field in {'title', 'description'}:
        return getattr(row, field, '') or ''
    return next((tag.quote for tag in getattr(getattr(row, 'advisor_evidence', None), 'source_tags', ())
        if tag.field == field), None)


def occurrence(row, source, field, source_start, source_end, reply_start):
    """Called with renderer-owned raw offsets, never model supplied spans."""
    raw = _field(row, field)
    if (not getattr(row, 'listing_id', None) or not getattr(row, 'observation_id', None)
            or not isinstance(source, str) or not source
            or not isinstance(raw, str) or type(source_start) is not int or type(source_end) is not int
            or type(reply_start) is not int or not 0 <= source_start < source_end <= len(raw)):
        return None
    text = raw[source_start:source_end]
    return SourceQuotationOccurrence(str(row.listing_id), str(row.observation_id), source,
        field, source_start, source_end, text, reply_start, reply_start + len(text), _digest(raw))


def diagnostic_occurrences(fragment, row, source, terms, reply_start):
    """Map explicitly rendered typed terms, not arbitrary quoted answer text.

    The caller supplies this source's bounded diagnostic fragment and its typed
    terms. A different source block or another occurrence cannot borrow it.
    """
    found = []
    for term in terms:
        if not term.span or not term.quote:
            continue
        marker = '“' + term.quote + '”'
        cursor = 0
        while (start := fragment.find(marker, cursor)) >= 0:
            item = occurrence(row, source, term.field, *term.span, reply_start + start + 1)
            if item and item.text == term.quote:
                found.append(item)
            cursor = start + len(marker)
    return tuple(dict.fromkeys(found))


def excerpt_occurrences(excerpt, row, source, field, reply_start):
    """The existing excerpt renderer only inserts newlines between raw pieces.

    Attest each exact surviving raw piece separately, not inserted separators,
    surrounding generated prose or an overbroad title/body block.
    """
    raw = _field(row, field)
    if not isinstance(raw, str):
        return ()
    found, cursor, offset = [], 0, 0
    for piece in excerpt.split('\n'):
        if piece:
            start = raw.find(piece, cursor)
            if start < 0:
                return ()
            item = occurrence(row, source, field, start, start + len(piece), reply_start + offset)
            if item:
                found.append(item)
            cursor = start + len(piece)
        offset += len(piece) + 1
    return tuple(found)


def current_source_binding(row, handle, tools):
    """Shared current owned observation fence; this alone grants no quotation."""
    from api.services.rental_advice_delivery import _source_handle
    source = tools.observations.get(handle, {})
    registration = tools.sources.get(handle, {})
    binding = source.get('binding', {})
    if (row is None or getattr(row, 'is_active', True) is False
            or getattr(row, 'is_latest_observation', True) is False
            or row.listing_id not in tools.observed_listing_ids
            or _source_handle(row, tools) is None
            or row.listing_id not in tools.source_listing_ids.get(handle, ())
            or source.get('status') != 'succeeded'
            or source.get('tool') not in {'listings.search', 'listings.detail'}
            or registration.get('tool') != source.get('tool')
            or source.get('catalog_revision') != getattr(tools.search_result.projection, 'catalog_revision', None)):
        return None
    exposed = ([source['listing']] if isinstance(source.get('listing'), dict) else [])
    exposed += [entry for name in ('listings', 'exploration_candidates', 'candidate_index')
                for entry in source.get(name, ()) if isinstance(entry, dict)]
    if not any(str(entry.get('listing_id')) == str(row.listing_id)
            and str(entry.get('observation_id')) == str(row.observation_id) for entry in exposed):
        return None
    for key in ('task_id', 'user_id', 'run_id', 'message_id'):
        if binding.get(key) is not None and str(binding[key]) != str(getattr(tools, key, '')):
            return None
    return _digest((str(row.listing_id), str(row.observation_id), registration,
        source, tools.source_listing_ids.get(handle)))


def _source_snapshot(occurrences, tools):
    rows = {str(row.listing_id): row for row in getattr(getattr(tools, 'search_result', None), 'listings', ())}
    snapshot = []
    for item in occurrences:
        if (not isinstance(item, SourceQuotationOccurrence)
                or any(type(value) is not int for value in (
                    item.source_start, item.source_end, item.reply_start, item.reply_end))
                or not 0 <= item.source_start < item.source_end
                or not 0 <= item.reply_start < item.reply_end
                or item.reply_end - item.reply_start != len(item.text)):
            return None
        row = rows.get(item.listing_id)
        if row is None or str(row.observation_id) != item.observation_id:
            return None
        binding = current_source_binding(row, item.source, tools)
        if binding is None:
            return None
        raw = _field(row, item.field)
        if (not isinstance(raw, str) or _digest(raw) != item.field_sha256
                or item.source_end > len(raw)
                or raw[item.source_start:item.source_end] != item.text):
            return None
        snapshot.append((item, binding))
    return _digest(snapshot)


def _proof_context(tools, owner_tools):
    return _digest((_context(tools), _context(owner_tools))) if owner_tools is not None else _context(tools)


def issue_source_quotations(answer, tools, occurrences, *, owner_tools=None):
    """Canonical-renderer issuance; no model-accessible attestation argument."""
    occurrences = tuple(dict.fromkeys(item for item in occurrences if item is not None))
    if not occurrences or getattr(answer, 'calls', ()) or getattr(answer, 'action', 'answer') != 'answer':
        return answer
    if any(type(item.reply_start) is not int or type(item.reply_end) is not int
            or not 0 <= item.reply_start < item.reply_end <= len(answer.reply)
            or answer.reply[item.reply_start:item.reply_end] != item.text for item in occurrences):
        return answer
    snapshot = _source_snapshot(occurrences, tools)
    if snapshot is not None:
        ledger = getattr(tools, '_source_quotation_attestations', None)
        if ledger is None:
            ledger = tools._source_quotation_attestations = {}
        key = _payload(answer)
        ledger[key] = _Attestation(key, _proof_context(tools, owner_tools), snapshot, occurrences)
        while len(ledger) > 16:
            del ledger[next(iter(ledger))]
    return answer


def source_quotation_occurrences(answer, tools, *, owner_tools=None):
    """Final check of full payload, current context, source and exact occurrence."""
    if getattr(answer, 'calls', ()) or getattr(answer, 'action', 'answer') != 'answer':
        return ()
    proof = getattr(tools, '_source_quotation_attestations', {}).get(_payload(answer))
    if (not isinstance(proof, _Attestation) or proof.payload_sha256 != _payload(answer)
            or proof.context_sha256 != _proof_context(tools, owner_tools)
            or proof.source_sha256 != _source_snapshot(proof.occurrences, tools)):
        return ()
    if any(answer.reply[item.reply_start:item.reply_end] != item.text for item in proof.occurrences):
        return ()
    return proof.occurrences


def source_quotation_spans(answer, tools, *, owner_tools=None):
    return tuple((item.reply_start, item.reply_end, item.text)
        for item in source_quotation_occurrences(answer, tools, owner_tools=owner_tools))


def carry_source_quotations(before, after, tools):
    """Only server compiler transforms can bind an already attested payload."""
    if source_quotation_spans(before, tools):
        proof = tools._source_quotation_attestations[_payload(before)]
        issue_source_quotations(after, tools, proof.occurrences)
    from api.services.rental_source_facet_delivery import carry_source_facet_delivery
    carry_source_facet_delivery(before, after, tools)
    return after
