"""Current-input rejected work is an obligation, never authority for its values."""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.domain.preferences import (
    PreferenceField,
    PreferencePatch,
    apply_preference_patch,
    grounded_rental_profile,
)
from api.domain.rental_need_changes import (
    FIELDS,
    STRENGTH_FIELDS,
    RentalNeedChanges,
    UpdatePreferences,
)


class UpdateTarget(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    field: str
    action: Literal['set', 'remove', 'acknowledge', 'profile', 'reset', 'notes', 'unknown']


def action_targets(payload):
    """Read declarations only. Never retain, convert, compare or adopt values."""
    if not isinstance(payload, dict):
        return ()
    targets = set()
    declared = set(RentalNeedChanges.model_fields) | set(UpdatePreferences.model_fields)
    if set(payload) - declared:
        targets.add(UpdateTarget(field='unknown', action='unknown'))
    for collection in ('operations', 'clear_fields', 'acknowledgements'):
        if collection in payload and not isinstance(payload[collection], (list, tuple)):
            targets.add(UpdateTarget(field='unknown', action='unknown'))
    known = {field.value for field in PreferenceField}
    for key, field in FIELDS.items():
        if payload.get(key) is not None:
            targets.add(UpdateTarget(field=field, action='set'))
    for modifier, key in STRENGTH_FIELDS.items():
        if payload.get(modifier) is not None:
            targets.add(UpdateTarget(field=FIELDS[key], action='set'))
    for operation in payload.get('operations', ()) if isinstance(payload.get('operations', ()), (list, tuple)) else ():
        if (isinstance(operation, dict) and isinstance(operation.get('f'), str)
                and operation['f'] in known):
            targets.add(UpdateTarget(field=operation['f'], action='remove' if operation.get('o') == 'remove' else 'set'))
        else:
            targets.add(UpdateTarget(field='unknown', action='unknown'))
    for field in payload.get('clear_fields', ()) if isinstance(payload.get('clear_fields', ()), (list, tuple)) else ():
        canonical = FIELDS.get(field, field) if isinstance(field, str) else None
        targets.add(UpdateTarget(field=canonical if canonical in known else 'unknown',
            action='remove' if canonical in known else 'unknown'))
    for acknowledgement in payload.get('acknowledgements', ()) if isinstance(payload.get('acknowledgements', ()), (list, tuple)) else ():
        if (isinstance(acknowledgement, dict) and isinstance(acknowledgement.get('f'), str)
                and acknowledgement['f'] in known):
            targets.add(UpdateTarget(field=acknowledgement['f'], action='acknowledge'))
        else:
            targets.add(UpdateTarget(field='unknown', action='unknown'))
    if payload.get('profile') is not None:
        targets.add(UpdateTarget(field='profile', action='profile'))
    if payload.get('reset_search') is not None and payload.get('reset_search') is not False:
        targets.add(UpdateTarget(field='reset', action='reset'))
    if any(payload.get(key) for key in ('notes', 'note_clauses', 'context_clause_indices', 'withdraw_notes', 'withdraw_context_ids')):
        targets.add(UpdateTarget(field='notes', action='notes'))
    return tuple(sorted(targets, key=lambda target: (target.field, target.action)))


def rejected_targets(generation):
    if generation is None:
        return ()
    try:
        payload = json.loads(generation.content)
    except (TypeError, ValueError):
        return ()  # Undecodable prose cannot establish even an action name.
    if not isinstance(payload, dict):
        return ()
    raw_calls = payload.get('calls')
    calls = list(raw_calls or ()) if isinstance(raw_calls, (list, tuple)) else (
        [raw_calls] if isinstance(raw_calls, dict) else [])
    opaque_call = raw_calls == 'preferences.propose'
    opaque_native = False
    raw_native = payload.get('tool_calls')
    native_calls = raw_native if isinstance(raw_native, (list, tuple)) else (
        (raw_native,) if isinstance(raw_native, dict) else ())
    if raw_native == 'update_requirements':
        opaque_native = True
    for native in native_calls:
        if native == 'update_requirements':
            opaque_native = True
            continue
        function = native.get('function', {}) if isinstance(native, dict) else {}
        if not isinstance(function, dict):
            opaque_native = opaque_native or function == 'update_requirements'
            continue
        if function.get('name') != 'update_requirements':
            continue
        try:
            arguments = json.loads(function.get('arguments', '{}'))
        except (ValueError, TypeError):
            arguments = None
        if isinstance(arguments, dict):
            calls.append({'tool': 'preferences.propose', **arguments})
        else:
            opaque_native = True
    targets = {UpdateTarget(field='unknown', action='unknown')} if opaque_native or opaque_call else set()
    for call in calls:
        if isinstance(call, dict) and call.get('tool') == 'preferences.propose':
            targets.update(action_targets(call))
        elif call == 'preferences.propose':
            targets.add(UpdateTarget(field='unknown', action='unknown'))
    return tuple(sorted(targets, key=lambda target: (target.field, target.action)))


class CurrentUpdateObligation(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    source_message_id: str
    unresolved: tuple[UpdateTarget, ...] = ()
    accepted: tuple[UpdateTarget, ...] = ()

    def reject(self, targets):
        return self.model_copy(update={'unresolved': tuple(sorted((set(self.unresolved) | set(targets)) - set(self.accepted),
            key=lambda target: (target.field, target.action)))})

    def accept(self, targets, *, source_message_id):
        if source_message_id != self.source_message_id:
            return self
        return self.model_copy(update={
            'unresolved': tuple(target for target in self.unresolved if target not in set(targets)),
            'accepted': tuple(sorted(set(self.accepted) | set(targets), key=lambda target: (target.field, target.action)))})


def staged_current_targets(call, tools, message_id):
    """Only validated staged current-input evidence discharges a target.

    A generic later patch, an empty call, reset, old echoed value, revision or
    model acknowledgement is not proof that rejected siblings were applied.
    """
    if message_id != tools.message_id:
        return ()
    try:
        # Completion consumes the same server-owned renter binding as the
        # sole writer. A second legacy profile recognizer is not an authority
        # to leave accepted work pending (or accept a helper's occupation).
        actor_binding = tools.current_renter_actor_binding(reset_search=call.reset_search)
    except ValueError:
        return ()
    targets = set()
    for operation in tools.patch.operations:
        if operation.source_message_id == message_id and any(
                item.f == operation.field and item.o == operation.op for item in call.operations):
            targets.add(UpdateTarget(field=operation.field.value, action=operation.op))
    for acknowledgement in tools.patch.acknowledgements:
        if acknowledgement.source_message_id == message_id and any(item.f == acknowledgement.field for item in call.acknowledgements):
            targets.add(UpdateTarget(field=acknowledgement.field.value, action='acknowledge'))
    # The normal staging reducer drops unchanged echoes before applying them.
    # A no-op can discharge rejected work only after independently validating
    # its CURRENT literal and comparing its typed value with accepted state.
    accepted = {value.field: value for value in tools.state.values}
    raw_patch = call.patch(tools.original.revision, message_id, tools.message)
    for operation in raw_patch.operations:
        value = accepted.get(operation.field)
        if (operation.op != 'set' or value is None or value.value != operation.value
                or value.strength != operation.strength or operation.source_message_id != message_id):
            continue
        try:
            apply_preference_patch(tools.original,
                PreferencePatch(base_revision=tools.original.revision, operations=(operation,)),
                client_message_id=message_id, user_message=tools.message,
                proposed_profile=None, strict_proposal=True, **actor_binding)
        except ValueError:
            continue
        targets.add(UpdateTarget(field=operation.field.value, action='set'))
    if (call.profile is not None and not call.recover_source_message_id
            and tools.profile == call.profile
            and grounded_rental_profile(call.profile, tools.message,
                actor_context=actor_binding.get('actor_context'))):
        targets.add(UpdateTarget(field='profile', action='profile'))
    if call.reset_search and tools.context_reset:
        targets.add(UpdateTarget(field='reset', action='reset'))
    if call.notes or call.note_clauses or call.withdraw_notes:
        targets.add(UpdateTarget(field='notes', action='notes'))
    return tuple(targets)
