"""Project one currently applicable prior execution receipt without re-execution.

All original task/run/tool/checkpoint/source proofs remain in their existing
rows. This view contains no listing IDs or source handles and is deliberately
NOT hydrated into current observations, tool nodes or execution permissions.
"""
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import select

from api.domain.preferences import PreferenceField as F
from api.domain.rental_execution_receipts import (
    PreviousExecutionReceipts,
    PreviousPlaceReceipt,
    PreviousSearchReceipt,
)
from api.domain.rental_progressive import RentalTaskState
from api.enrichment.domain import AddressResolution
from api.persistence.models import (
    CommuteDestination,
    OwnedProviderResult,
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)
from api.services.location_references import (
    StationReferenceLookup,
    destination_reference_disclosure,
)
from api.services.rental_destination_address import (
    CurrentDestinationAddress,
    CurrentDestinationAddressLookup,
    current_destination_address,
)
from api.services.rental_preferences import request_hash

DESTINATIONS = {F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}


def _time(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError('RECEIPT.INVALID_TIME')
    return value


def _same_point(left, right):
    # The existing endpoint table persists provider coordinates at Numeric(9,6).
    return Decimal(str(left)).quantize(Decimal('0.000001')) == Decimal(str(right))


def _owned_execution(tool, run, turn, checkpoint, *, owner, task_id, epoch):
    """Original immutable request and succeeded checkpoint node, not reply prose."""
    if (tool is None or run is None or turn is None or not isinstance(checkpoint, dict)
            or not isinstance(turn.user_message, str)
            or type(checkpoint.get('epoch')) is not int
            or str(tool.task_id) != str(task_id) or str(run.task_id) != str(task_id)
            or str(turn.task_id) != str(task_id) or str(tool.run_id) != str(run.id)
            or str(turn.workflow_run_id) != str(run.id) or turn.sequence < epoch
            or tool.status != 'succeeded' or turn.client_message_id != run.client_message_id
            or run.request_hash != request_hash(task_id=task_id, client_message_id=run.client_message_id,
                base_revision=run.expected_preference_revision, message=turn.user_message)):
        return False
    try:
        state = RentalTaskState.model_validate(checkpoint)
    except (TypeError, ValueError):
        return False
    from api.services.rental_task_lifecycle import digest
    return (state.owner_id == str(owner) and state.task_id == str(task_id)
        and state.run_id == str(run.id) and state.message_id == run.client_message_id
        and state.epoch == epoch and state.base_revision == tool.expected_preference_revision
        and any(node.status == 'succeeded' and node.tool == tool.tool_name
            and node.tool_run_id == str(tool.id) and node.parameters_sha256 == digest(tool.parameters)
            for node in state.nodes))


def project_place_receipt(*, task, state, epoch, destination, tool, run, turn, checkpoint,
                          cache=None, prior_state=None, now=None):
    """Strict pure projection; a damaged newest proof never falls back to notes."""
    now = now or datetime.now(UTC)
    values = tuple(v for v in state.values if v.field in DESTINATIONS)
    if (task.status != 'active' or len(values) != 1 or destination is None
            or destination.user_id != task.user_id or str(destination.task_id) != str(task.id)
            or not destination.is_current or destination.raw_text != str(values[0].value)
            or destination.ambiguous or destination.provider != 'onemap'
            or destination.provider_version != 'common-elastic-v2'
            or not 0 <= destination.source_preference_revision <= state.revision
            or not _owned_execution(tool, run, turn, checkpoint, owner=task.user_id,
                task_id=task.id, epoch=epoch)):
        return None
    query = destination.raw_text
    result = tool.result
    if (tool.tool_name != 'places.lookup' or not isinstance(result, dict)
            or not isinstance(tool.parameters, dict) or tool.parameters.get('query') != query or result.get('query') != query
            or result.get('status') != 'succeeded'
            or result.get('resolution_status') != 'resolved_reference'):
        return None
    try:
        resolution = AddressResolution.model_validate(result.get('resolution'))
        observed = _time(result.get('observed_at'))
        expiry = _time(destination.expires_at)
        if (not StationReferenceLookup._trusted(resolution) or resolution.query_text != query
                or resolution.standardized_address != destination.standardized_address
                or resolution.postal_code != destination.postal_code
                or not _same_point(resolution.latitude, destination.latitude)
                or not _same_point(resolution.longitude, destination.longitude)
                or observed > now or expiry <= now):
            return None
        assumption = destination_reference_disclosure(query)
        user_address = None
        identity_scope = 'public_reference'
        campus_label = 'not_established'
        binding = result.get('reference_binding')
        if binding is not None:
            if not isinstance(binding, dict):
                return None
            proof = CurrentDestinationAddress(**{key: binding[key] for key in CurrentDestinationAddress.__dataclass_fields__})
            if (proof.schema != 'rental-current-destination-address-v1' or proof.owner_id != task.user_id
                    or proof.task_id != str(task.id) or proof.message_id != run.client_message_id
                    or type(proof.epoch) is not int or proof.epoch != epoch or proof.canonical != query
                    or binding.get('verified_address') != resolution.standardized_address
                    or turn.user_message[slice(*proof.address_span)] != proof.address
                    or turn.user_message[slice(*proof.campus_span)] != proof.campus_quote
                    or binding.get('provider_identity_scope') not in {'institution_and_address', 'campus_and_address'}):
                return None
            # Reuse the original current-user relation proof rather than
            # treating arbitrary JSON metadata/notes as source authority.
            proof_state = RentalTaskState.model_validate(checkpoint)
            if prior_state is None or not isinstance(turn.preference_state, dict):
                return None
            prior_values = type(state).model_validate(turn.preference_state)
            observation = result.get('_rental_observation') or {}
            if not isinstance(observation, dict) or not isinstance(observation.get('fields', {}), dict):
                return None
            original = current_destination_address(SimpleNamespace(task_protocol='rental-task-context-v2',
                user_id=task.user_id, task_id=task.id, message_id=run.client_message_id,
                context_epoch_start_turn=epoch, context_reset=bool(observation.get('fields', {}).get('context_reset')),
                task_state=proof_state, state=prior_values, original=prior_state,
                message=turn.user_message), query)
            if original is None or original.payload() != {**proof.payload(),
                    'campus_span': tuple(proof.campus_span), 'address_span': tuple(proof.address_span)}:
                return None
            from api.services.conversation_commutes import DestinationLookup
            verified = CurrentDestinationAddressLookup(DestinationLookup(SimpleNamespace(
                resolve=lambda query: resolution)), original)
            checked = verified.resolve(query)
            if verified.identity_scope != binding['provider_identity_scope'] or not StationReferenceLookup._trusted(checked):
                return None
            expiry = min(expiry, _time(binding['reference_expires_at']))
            user_address = proof.address
            identity_scope = binding['provider_identity_scope']
            campus_label = 'provider_named' if identity_scope == 'campus_and_address' else 'user_reported'
            assumption = None  # Typed scope/label + reference_only retain the distinction.
        if binding is None and result.get('shared_task_reference') is not None:
            from api.services.dynamic_places import reference_key
            if result['shared_task_reference'] != reference_key(task.user_id, task.id, query):
                return None
            if (cache is None or cache.owner_user_id != task.user_id
                    or cache.kind != 'task-place:common-elastic-v2' or not cache.payload):
                return None
            cached = AddressResolution.model_validate(cache.payload)
            if (cached.query_text != query or cached.standardized_address != resolution.standardized_address
                    or not StationReferenceLookup._trusted(cached)):
                return None
            expiry = min(expiry, _time(cache.expires_at))
        if expiry <= now or observed > expiry:
            return None
        return PreviousPlaceReceipt(query=query, user_address=user_address,
            verified_address=resolution.standardized_address, identity_scope=identity_scope, campus_label=campus_label,
            observed_at=observed, expires_at=expiry, read_at=now, assumption=assumption)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None


def project_search_receipt(*, task, epoch, destination, tool, run, turn, checkpoint, now=None):
    now = now or datetime.now(UTC)
    if not _owned_execution(tool, run, turn, checkpoint, owner=task.user_id, task_id=task.id, epoch=epoch):
        return None
    result = tool.result
    parameters = tool.parameters if isinstance(tool.parameters, dict) else {}
    request = parameters.get('request')
    reference = result.get('retrieval_reference') if isinstance(result, dict) else None
    if (tool.tool_name != 'listings.search' or not isinstance(result, dict)
            or result.get('status') != 'succeeded'
            or not isinstance(turn.response_payload, dict) or not isinstance(request, dict)
            or not isinstance(reference, dict)
            or request.get('destination_anchors') != [destination.raw_text]
            or reference.get('reference_address') != destination.standardized_address):
        return None
    try:
        completed = _time(tool.completed_at)
        if completed > now:
            return None
        if not isinstance(result.get('listings'), list) or not isinstance(result.get('exploration_candidates'), list):
            return None
        recommendation = turn.response_payload.get('recommendation') or {}
        if not isinstance(recommendation, dict) or not isinstance(recommendation.get('confirmed_matches', []), list):
            return None
        rows = [*result['listings'], *result['exploration_candidates']]
        if any(not isinstance(row, dict) or not isinstance(row.get('listing_id'), str) for row in rows):
            return None
        from api.services.conversation_context import displayed_historical_rows
        displayed = displayed_historical_rows(turn.response_payload)
        return PreviousSearchReceipt(completed_at=completed,
            returned_details=len({row['listing_id'] for row in rows}),
            displayed=len({row['listing_id'] for row in displayed}),
            confirmed_matches=len(recommendation.get('confirmed_matches', [])))
    except (KeyError, TypeError, ValueError):
        return None


def load_previous_execution_receipts(session, *, task, state, epoch, now=None):
    """Newest exact owned proof only; no model/provider calls or fallback writes."""
    now = now or datetime.now(UTC)
    values = tuple(v for v in state.values if v.field in DESTINATIONS)
    if len(values) != 1:
        return None
    query = str(values[0].value)
    destinations = list(session.scalars(select(CommuteDestination).where(
        CommuteDestination.task_id == task.id, CommuteDestination.user_id == task.user_id,
        CommuteDestination.is_current.is_(True), CommuteDestination.raw_text == query)))
    if len(destinations) != 1:
        return None
    destination = destinations[0]
    def execution(tool):
        if tool is None:
            return None, None, None
        run = session.get(RentalWorkflowRun, tool.run_id)
        turn = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.workflow_run_id == tool.run_id, RentalPreferenceTurn.task_id == task.id))
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == tool.run_id,
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        return run, turn, checkpoint.payload.get('state') if checkpoint and isinstance(checkpoint.payload, dict) else None
    place = session.scalar(select(RentalWorkflowToolRun).where(
        RentalWorkflowToolRun.task_id == task.id, RentalWorkflowToolRun.tool_name == 'places.lookup',
        RentalWorkflowToolRun.status == 'succeeded',
        RentalWorkflowToolRun.parameters['query'].astext == query)
        .order_by(RentalWorkflowToolRun.created_at.desc()).limit(1))
    run, turn, checkpoint = execution(place)
    cache_key = place.result.get('shared_task_reference') if place is not None and isinstance(place.result, dict) else None
    cache = session.get(OwnedProviderResult, cache_key) if isinstance(cache_key, str) else None
    prior = (session.scalar(select(RentalPreferenceTurn).where(
        RentalPreferenceTurn.task_id == task.id, RentalPreferenceTurn.sequence < turn.sequence)
        .order_by(RentalPreferenceTurn.sequence.desc()).limit(1)) if turn is not None else None)
    try:
        prior_state = type(state).model_validate(prior.preference_state) if prior is not None else None
    except (TypeError, ValueError):
        prior_state = None
    fact = project_place_receipt(task=task, state=state, epoch=epoch, destination=destination,
        tool=place, run=run, turn=turn, checkpoint=checkpoint, cache=cache, prior_state=prior_state, now=now)
    if fact is None:
        return None
    search = session.scalar(select(RentalWorkflowToolRun).where(
        RentalWorkflowToolRun.task_id == task.id, RentalWorkflowToolRun.tool_name == 'listings.search',
        RentalWorkflowToolRun.status == 'succeeded',
        RentalWorkflowToolRun.parameters['request']['destination_anchors'].contains([query]))
        .order_by(RentalWorkflowToolRun.created_at.desc()).limit(1))
    run, turn, checkpoint = execution(search)
    history = project_search_receipt(task=task, epoch=epoch, destination=destination,
        tool=search, run=run, turn=turn, checkpoint=checkpoint, now=now)
    return PreviousExecutionReceipts(place=fact, search=history)


def previous_execution_model_view(context):
    value = context.previous_execution_receipts
    header = {'coverage': 'validated_current_only; absence_does_not_mean_no_past_execution'}
    if value is None:
        return header
    # Same absolute instants, displayed in the application's local timezone.
    # Persisted UTC proof and the original read/expiry instants remain unchanged.
    view = value.model_dump(mode='json', exclude_none=True)
    zone = ZoneInfo('Asia/Singapore')
    place = value.place
    for field in ('observed_at', 'expires_at', 'read_at'):
        view['place'][field] = getattr(place, field).astimezone(zone).isoformat()
    view['place']['valid_at_read'] = place.observed_at <= place.read_at < place.expires_at
    if value.search is not None:
        view['search']['completed_at'] = value.search.completed_at.astimezone(zone).isoformat()
    return {**header, 'timezone': zone.key, **view}
