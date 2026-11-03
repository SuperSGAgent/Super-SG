"""Server-bound same-message correction; never a preference/permission authority.

Dynamic wire models are proposals only. Expansion always returns through the
original full understanding, current provenance and sole writer preflight.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model
from pydantic_core import PydanticUndefined

from api.domain.rental_need_changes import (
    _DEPENDENCY_GROUPS,
    FIELDS,
    STRENGTH_FIELDS,
    VALUE_ARGUMENTS,
    NeedChangesResolution,
    RentalNeedArgumentError,
    RentalNeedChanges,
    merge_need_change_groups,
    resolve_need_changes,
)
from api.domain.rental_progressive import (
    TaskProposalBindingError,
    bind_task_control_v2,
    bind_task_proposal_v2,
)
from api.domain.rental_update_obligation import CurrentUpdateObligation, UpdateTarget
from api.domain.renter_actor import validate_renter_actor_context
from api.llm.schema_annotations import validation_schema
from api.llm.schema_factorization import factor_schema

Preflight = Callable[[NeedChangesResolution], NeedChangesResolution]
_VALUES = set(VALUE_ARGUMENTS) | set(STRENGTH_FIELDS)
_NOTES = {'context_clause_indices', 'withdraw_context_ids'}
_SELECTORS = {'soft_fields', 'clear_fields', 'evidence_clauses'}
_SOURCE_GOALS = {'source_inspection', 'explanation', 'owned_comparison'}


class TaskCorrectionError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _sha(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


@dataclass(frozen=True)
class TaskCorrectionBinding:
    owner_id: str
    task_id: str
    run_id: str
    message_id: str
    epoch: int
    base_preference_revision: int
    current_message_sha256: str
    current_preference_state_sha256: str
    current_actor_context_sha256: str
    accepted_task_sha256: str

    @property
    def owned_context(self):
        return {key: getattr(self, key) for key in ('owner_id', 'task_id', 'message_id', 'epoch')}


def make_task_correction_binding(*, owned_context, run_id, message,
        preference_state, actor_context, accepted_task=None):
    if (not isinstance(owned_context, dict) or not isinstance(message, str)
            or any(not isinstance(owned_context.get(k), str) or not owned_context[k]
                for k in ('owner_id', 'task_id', 'message_id'))
            or type(owned_context.get('epoch')) is not int or not isinstance(run_id, str) or not run_id):
        raise TaskCorrectionError('TASK.CORRECTION_OWNED_BINDING_REQUIRED')
    if actor_context is not None:
        validate_renter_actor_context(actor_context, owned_context=owned_context, message=message)
    return TaskCorrectionBinding(**{k: owned_context[k] for k in ('owner_id', 'task_id', 'message_id', 'epoch')},
        run_id=run_id, base_preference_revision=preference_state.revision,
        current_message_sha256=hashlib.sha256(message.encode()).hexdigest(),
        current_preference_state_sha256=_sha(preference_state.model_dump(mode='json')),
        current_actor_context_sha256=_sha(asdict(actor_context) if actor_context is not None else None),
        accepted_task_sha256=_sha(accepted_task.model_dump(mode='json') if accepted_task is not None else None))


def _check_binding(binding, message, state, actor):
    if not isinstance(binding, TaskCorrectionBinding):
        raise TaskCorrectionError('TASK.CORRECTION_SERVER_BINDING_REQUIRED')
    rebuilt = make_task_correction_binding(owned_context=binding.owned_context, run_id=binding.run_id,
        message=message, preference_state=state, actor_context=actor)
    for key in ('current_message_sha256', 'base_preference_revision',
            'current_preference_state_sha256', 'current_actor_context_sha256'):
        if getattr(rebuilt, key) != getattr(binding, key):
            raise TaskCorrectionError('TASK.CORRECTION_STALE_BINDING')


def _resolution_sha(resolution):
    return _sha({'groups': [{'key': g.key, 'targets': [t.model_dump() for t in g.targets],
        'action': g.action.model_dump(mode='json') if g.action is not None else None,
        'issues': g.issues} for g in resolution.groups],
        'declared': [t.model_dump() for t in resolution.declared_targets],
        'rejected': [t.model_dump() for t in resolution.rejected_targets], 'issues': resolution.issues})


@dataclass(frozen=True)
class PreparedTaskCorrection:
    lane: Literal['typed_proposal', 'pending_requirements', 'task_context', 'required_budget_argument']
    binding: TaskCorrectionBinding
    base_json: str
    original_base_sha256: str
    original_resolution: NeedChangesResolution
    resolution_sha256: str
    permitted_arguments: tuple[str, ...]
    pending_execution_targets: tuple[UpdateTarget, ...]
    classification: str
    allow_commute: bool
    wire_model: type[BaseModel]
    schema_sha256: str
    scope_sha256: str
    context_guard_sha256: str | None = None

    @property
    def schema(self):
        return self.wire_model.model_json_schema()

    @property
    def original_typed_base(self):
        from api.services.conversation_transport import (
            TaskLegacyUnderstandingV2,
            TaskUnderstandingV2,
        )
        cls = TaskUnderstandingV2 if self.allow_commute else TaskLegacyUnderstandingV2
        return cls.model_validate_json(self.base_json)


@dataclass(frozen=True)
class TaskCorrectionResult:
    merged_understanding: BaseModel
    execution_resolution: NeedChangesResolution | None
    pending_targets: tuple[UpdateTarget, ...]
    issues: tuple[dict, ...]


def _closure(targets):
    selected = set()
    for target in targets:
        if target.action == 'unknown' or target.field in {'unknown', 'reset'}:
            raise TaskCorrectionError('TASK.CORRECTION_UNMAPPED_TARGET')
        matches = {k for k, v in FIELDS.items() if v == target.field}
        if target.field == 'profile':
            matches.add('profile')
        if target.field == 'notes':
            matches.update(_NOTES)
        if not matches:
            raise TaskCorrectionError('TASK.CORRECTION_UNMAPPED_TARGET')
        selected.update(matches)
    # The canonical resolver's one registry, not a parallel dependency table.
    for members in _DEPENDENCY_GROUPS.values():
        if members & selected:
            selected.update(members)
    selected.update(k for k, v in STRENGTH_FIELDS.items() if v in selected)
    return tuple(sorted(selected))


def _projected_schema(cls, *args, **kwargs):
    schema = BaseModel.model_json_schema.__func__(cls, *args, **kwargs)
    return factor_schema(validation_schema(schema))


def _wire_model(selected, allow_commute):
    from api.services.conversation_transport import (
        TaskLegacyUnderstandingV2,
        TaskUnderstandingV2,
    )
    root = TaskUnderstandingV2 if allow_commute else TaskLegacyUnderstandingV2
    selected = set(selected)
    fields = {}
    for name in selected:
        field = deepcopy(RentalNeedChanges.model_fields[name])
        fields[name] = (field.annotation, field)
    if selected:
        for key in _SELECTORS:
            field = deepcopy(RentalNeedChanges.model_fields[key])
            if key == 'soft_fields':
                names = tuple(sorted(selected & set(FIELDS)))
                if not names:
                    continue
                annotation = tuple[Literal[*names], ...]
            elif key == 'clear_fields':
                names = tuple(sorted((selected & set(FIELDS)) | {FIELDS[k] for k in selected if k in FIELDS}))
                if not names:
                    continue
                annotation = tuple[Literal[*names], ...]
            else:
                names = tuple(sorted(selected & _VALUES))
                if not names:
                    continue
                annotation = dict[Literal[*names], Annotated[int, Field(strict=True, ge=0, le=99)]]
            fields[key] = (annotation, field)
        need = create_model('TaskCorrectionNeedValuesV1', __config__=ConfigDict(extra='forbid'), **fields)
    else:
        need = None
    top = {}
    for key, original in root.model_fields.items():
        field = deepcopy(original)
        if key == 'changes':
            if need is None:
                continue
            # Omission retains server candidate; explicit null is NOT clearing.
            top[key] = (need, field)
        elif key == 'task_context':
            from api.domain.rental_progressive import RentalTaskProposalV2
            field.default = PydanticUndefined
            top[key] = (RentalTaskProposalV2, field)
        else:
            top[key] = (field.annotation, field)
    model = create_model('TaskCorrectionUnderstandingV1', __config__=ConfigDict(extra='forbid'), **top)
    model.model_json_schema = classmethod(_projected_schema)
    return model


def _typed_base(base, allow_commute, message):
    from api.services.conversation_transport import (
        TaskLegacyUnderstandingV2,
        TaskUnderstandingV2,
    )
    expected = TaskUnderstandingV2 if allow_commute else TaskLegacyUnderstandingV2
    if type(base) is not expected:
        raise TaskCorrectionError('TASK.CORRECTION_FULL_TYPED_BASE_REQUIRED')
    # Revalidate rather than trusting model_copy bypasses, then bind exact parent scope.
    base = expected.model_validate(base.model_dump(mode='json', exclude_unset=True))
    if base.task_context is None:
        raise TaskCorrectionError('TASK.CORRECTION_BOUND_PURPOSE_REQUIRED')
    try:
        purpose = bind_task_proposal_v2(base.task_context, message=message)
        bind_task_control_v2(base.task_context, message=message)
    except TaskProposalBindingError as exc:
        # An optional smaller packet needs the complete original parent scope.
        # Component admission may have accepted independent current needs while
        # rejecting another goal; that does not make its old quote a new parent.
        raise TaskCorrectionError('TASK.CORRECTION_PARENT_BINDING_REJECTED') from exc
    if any(g.kind in _SOURCE_GOALS or g.listing_ids for g in purpose.goals):
        raise TaskCorrectionError('TASK.CORRECTION_SOURCE_BINDING_REQUIRED')
    if base.changes is not None and (base.changes.reset_search or base.changes.recover_source_message_id):
        raise TaskCorrectionError('TASK.CORRECTION_GLOBAL_CONTROL_UNSUPPORTED')
    return base, purpose


def _resolve(base, message, state, actor, binding, preflight):
    if base.changes is None:
        return NeedChangesResolution(None, (), (), (), ())
    try:
        return preflight(resolve_need_changes(base.changes, message, prior_state=state,
            actor_context=actor, owned_context=binding.owned_context))
    except RentalNeedArgumentError as exc:
        # A structural candidate can contain a second, independent business
        # error. Context-only repair cannot freeze invalid needs as its parent.
        # Decline this optional lane; the original rejection remains auditable
        # and the full decoder still owns any subsequent proposal.
        raise TaskCorrectionError('TASK.CORRECTION_INVALID_NEED_ARGUMENT') from exc


def _prepare(lane, base, binding, resolution, targets, classification, allow_commute,
        context_guard_sha256=None):
    selected = _closure(targets)
    # Unknown declarations must not be hidden by a smaller schema.
    if any(t.action == 'unknown' for t in resolution.declared_targets):
        raise TaskCorrectionError('TASK.CORRECTION_UNMAPPED_TARGET')
    if lane == 'task_context':
        from api.domain.rental_progressive import RentalTaskProposalV2
        model = create_model('TaskContextCorrectionV1', __config__=ConfigDict(extra='forbid'),
            task_context=(RentalTaskProposalV2, ...))
        model.model_json_schema = classmethod(_projected_schema)
    else:
        model = _wire_model(selected, allow_commute)
    data = base.model_dump(mode='json', exclude_unset=True)
    prepared = PreparedTaskCorrection(lane, binding, _json(data), _sha(data), resolution,
        _resolution_sha(resolution), selected, tuple(targets), classification, allow_commute,
        model, _sha(model.model_json_schema()), '', context_guard_sha256)
    from dataclasses import replace
    return replace(prepared, scope_sha256=_scope_sha(prepared))


def prepare_task_context_correction(base, *, message, binding, preference_state,
        actor_context, classification, preflight_resolution, allow_commute, task_state):
    """Reauthor ONLY a rejected context, not a valid-parent correction shortcut.

    The immutable full structural candidate is server-owned. Nothing here
    accepts a goal, control, source or need, and no sibling has been executed.
    """
    controls = {'TASK.CONTROL_NOT_CURRENT_USER_REQUEST'}
    sources = {'TASK.SOURCE_SCOPE_NOT_BOUND'}
    source_quote = {'TASK.PURPOSE_NOT_CURRENT_USER_REQUEST'}
    if classification not in controls | sources | source_quote:
        return None
    _check_binding(binding, message, preference_state, actor_context)
    _check_context_state(task_state, binding)
    from api.services.conversation_transport import (
        TaskLegacyUnderstandingV2,
        TaskUnderstandingV2,
    )
    cls = TaskUnderstandingV2 if allow_commute else TaskLegacyUnderstandingV2
    if type(base) is not cls:
        raise TaskCorrectionError('TASK.CORRECTION_FULL_TYPED_BASE_REQUIRED')
    base = cls.model_validate(base.model_dump(mode='json', exclude_unset=True))
    if base.task_context is None or base.task_context.control == 'resume' or (base.changes is not None and (
            base.changes.reset_search or base.changes.recover_source_message_id)):
        return None
    if classification in source_quote:
        from api.domain.rental_progressive import source_quote_review_scopes
        if (base.changes is not None or base.place is not None or getattr(base, 'journey', None) is not None
                or source_quote_review_scopes(base.task_context, message=message) is None):
            return None
    try:
        bind_task_control_v2(base.task_context, message=message)
        purpose = bind_task_proposal_v2(base.task_context, message=message)
    except TaskProposalBindingError as exc:
        if exc.code != classification or classification not in controls | source_quote:
            return None
    else:
        if classification not in sources or not any(g.kind in _SOURCE_GOALS for g in purpose.goals):
            return None
    resolution = _resolve(base, message, preference_state, actor_context, binding, preflight_resolution)
    return _prepare('task_context', base, binding, resolution, (), classification, allow_commute,
        context_guard_sha256=_context_guard_sha(task_state))


def _check_context_state(state, binding):
    from api.domain.rental_progressive import RentalTaskState
    if (not isinstance(state, RentalTaskState)
            or any(getattr(state, key) != getattr(binding, key)
                for key in ('owner_id', 'task_id', 'run_id', 'message_id', 'epoch'))
            or binding.accepted_task_sha256 != _sha(None)
            or state.purpose is not None or state.nodes or state.proposed_actions
            or state.model_inflight or state.model_token_reservation
            or state.update_obligation is not None and state.update_obligation.accepted):
        raise TaskCorrectionError('TASK.CORRECTION_PRIOR_EXECUTION_OR_CONTEXT')


def _context_guard_sha(state):
    return _sha({'search_paused': state.search_paused,
        'accepted_control': state.accepted_control.model_dump(mode='json') if state.accepted_control else None,
        'update_obligation': state.update_obligation.model_dump(mode='json') if state.update_obligation else None})


def prepare_typed_proposal_correction(base, *, message, binding, preference_state,
        actor_context, classification, preflight_resolution, allow_commute):
    """Only a known typed/provenance-bound null-trip error; zero prior apply."""
    if classification != 'TASK.JOURNEY_SCOPE_UNRESOLVED':
        return None
    _check_binding(binding, message, preference_state, actor_context)
    base, purpose = _typed_base(base, allow_commute, message)
    if not any(g.kind == 'journey' for g in purpose.goals) or getattr(base, 'journey', None) is not None:
        return None
    resolution = _resolve(base, message, preference_state, actor_context, binding, preflight_resolution)
    return _prepare('typed_proposal', base, binding, resolution, resolution.rejected_targets,
        classification, allow_commute)


def prepare_pending_requirement_correction(base, *, message, binding, preference_state,
        actor_context, actual_resolution, current_obligation, accepted_task, allow_commute):
    """Existing actual pending groups; never re-execute accepted sibling groups."""
    _check_binding(binding, message, preference_state, actor_context)
    base, purpose = _typed_base(base, allow_commute, message)
    if (not isinstance(actual_resolution, NeedChangesResolution)
            or not isinstance(current_obligation, CurrentUpdateObligation)
            or current_obligation.source_message_id != binding.message_id
            or _sha(accepted_task.model_dump(mode='json')) != binding.accepted_task_sha256
            or purpose != accepted_task):
        raise TaskCorrectionError('TASK.CORRECTION_ACCEPTED_CONTEXT_MISMATCH')
    pending = set(current_obligation.unresolved)
    if not pending:
        return None
    if not pending <= set(actual_resolution.declared_targets):
        raise TaskCorrectionError('TASK.CORRECTION_UNMAPPED_TARGET')
    accepted = set(current_obligation.accepted)
    if pending & accepted:
        raise TaskCorrectionError('TASK.CORRECTION_PARTIALLY_APPLIED_GROUP')
    for group in actual_resolution.groups:
        if set(group.targets) & pending and set(group.targets) & accepted:
            raise TaskCorrectionError('TASK.CORRECTION_PARTIALLY_APPLIED_GROUP')
    closure = set(_closure(pending))
    accepted_arguments = set(_closure(accepted)) if accepted else set()
    if closure & accepted_arguments:
        raise TaskCorrectionError('TASK.CORRECTION_PARTIALLY_APPLIED_GROUP')
    return _prepare('pending_requirements', base, binding, actual_resolution,
        sorted(pending, key=lambda t: (t.field, t.action)), 'TASK.REQUIREMENT_PROPOSAL_UNRESOLVED', allow_commute)


def _required_argument_guard(state):
    return _sha({'context': _context_guard_sha(state),
        'nodes': [node.model_dump(mode='json') for node in state.nodes],
        'proposed_actions': state.proposed_actions})


def prepare_required_budget_argument(base, *, message, binding, preference_state,
        actor_context, actual_resolution, accepted_task, task_state, allow_commute):
    """Ask the model for a missing typed prerequisite, never extract a value.

    This is a server-observed readiness gap, NOT a rejected user edit. The
    existing bound request remains immutable. Only the original writer can
    accept a current literal budget; no-budget/source browsing is unaffected.
    """
    from dataclasses import replace

    from api.domain.preferences import PreferenceField as F
    from api.domain.rental_readiness import rental_input_assessment
    _check_binding(binding, message, preference_state, actor_context)
    base, purpose = _typed_base(base, allow_commute, message)
    if (accepted_task != purpose or task_state.purpose != accepted_task
            or binding.accepted_task_sha256 != _sha(accepted_task.model_dump(mode='json'))
            or any(getattr(task_state, key) != getattr(binding, key)
                for key in ('owner_id', 'task_id', 'run_id', 'message_id', 'epoch'))):
        raise TaskCorrectionError('TASK.CORRECTION_ACCEPTED_CONTEXT_MISMATCH')
    if (task_state.search_paused or task_state.model_inflight or task_state.model_token_reservation
            or not any(goal.kind == 'personal_comparison' for goal in purpose.goals)
            or any(goal.kind == 'source_browse' for goal in purpose.goals)
            or task_state.update_obligation is not None and task_state.update_obligation.unresolved
            or any(node.tool != 'preferences.propose' or node.status != 'succeeded'
                for node in task_state.nodes)
            or actual_resolution.rejected_targets
            or base.changes is None or base.changes.budget_ceiling_sgd is not None
            or rental_input_assessment(preference_state, '', personal_comparison=True).missing_fields
                != (F.BUDGET_MAX_MONTHLY_SGD,)):
        return None
    field = deepcopy(RentalNeedChanges.model_fields['budget_ceiling_sgd'])
    need = create_model('RequiredBudgetArgumentValuesV1', __config__=ConfigDict(extra='forbid'),
        budget_ceiling_sgd=(field.annotation, field),
        evidence_clauses=(dict[Literal['budget_ceiling_sgd'], Annotated[int, Field(strict=True, ge=0, le=99)]], Field(default_factory=dict)))
    model = create_model('RequiredBudgetArgumentV1', __config__=ConfigDict(extra='forbid'),
        changes=(need, ...))
    model.model_json_schema = classmethod(_projected_schema)
    prepared = _prepare('required_budget_argument', base, binding, actual_resolution,
        (), 'TASK.REQUIRED_TYPED_BUDGET_ARGUMENT_MISSING', allow_commute,
        context_guard_sha256=_required_argument_guard(task_state))
    prepared = replace(prepared, wire_model=model, schema_sha256=_sha(model.model_json_schema()),
        permitted_arguments=('budget_ceiling_sgd',))
    return replace(prepared, scope_sha256=_scope_sha(prepared))


def _scope_sha(prepared):
    return _sha({'lane': prepared.lane, 'binding': asdict(prepared.binding),
        'base': prepared.original_base_sha256, 'resolution': prepared.resolution_sha256,
        'schema': prepared.schema_sha256, 'selected': prepared.permitted_arguments,
        'targets': [t.model_dump() for t in prepared.pending_execution_targets],
        'classification': prepared.classification, 'allow_commute': prepared.allow_commute,
        **({'context_guard_sha256': prepared.context_guard_sha256}
            if prepared.context_guard_sha256 is not None else {})})


def correction_packet_metadata(prepared):
    return {'version': 'task-correction-v1', 'lane': prepared.lane,
        'binding': asdict(prepared.binding), 'original_base_sha256': prepared.original_base_sha256,
        'resolution_sha256': prepared.resolution_sha256, 'schema_sha256': prepared.schema_sha256,
        'scope_sha256': prepared.scope_sha256,
        'classification': prepared.classification, 'candidate_not_accepted_or_written': prepared.lane in {'typed_proposal', 'task_context'},
        **({'server_required_arguments': ['budget_ceiling_sgd'],
            'not_a_rejected_user_update': True,
            'instruction': 'Propose a budget ONLY if explicitly stated in this current message. Otherwise return changes empty. Do not infer from notes, prior budgets or defaults. Goal, control and all siblings are immutable.'}
            if prepared.lane == 'required_budget_argument' else {}),
        **({'context_guard_sha256': prepared.context_guard_sha256,
            'permitted_goal_kinds': sorted({g.kind for g in prepared.original_typed_base.task_context.goals}),
            'permitted_controls': ['unchanged', 'pause']}
            if prepared.lane == 'task_context' else {}),
        'correctable_arguments': list(prepared.permitted_arguments),
        'rejected_argument_issues': list(prepared.original_resolution.issues),
        'pending_targets': [t.model_dump() for t in prepared.pending_execution_targets],
        'unaccepted_goal_proposal': prepared.original_typed_base.task_context.model_dump(mode='json', exclude_none=True),
        'omission_retains_server_candidate': True}


def correction_schema(prepared):
    return deepcopy(prepared.schema)


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise TaskCorrectionError('TASK.CORRECTION_DUPLICATE_KEY')
        result[key] = value
    return result


def _expand_changes(base, correction, selected):
    merged = deepcopy(base or {})
    for key in ('soft_fields', 'clear_fields'):
        values = correction.get(key, ())
        if len(values) != len(set(values)):
            raise TaskCorrectionError('TASK.CORRECTION_DUPLICATE_SELECTOR')
    # An explicit remove replaces the server candidate's value, not set+remove.
    explicit_clears = {FIELDS.get(k, k) for k in correction.get('clear_fields', ())}
    if explicit_clears & {FIELDS[k] for k in FIELDS if correction.get(k) is not None}:
        raise TaskCorrectionError('TASK.CORRECTION_SET_CLEAR_CONFLICT')
    removed = {k for k in FIELDS if FIELDS[k] in explicit_clears}
    removed.update(k for k, field in STRENGTH_FIELDS.items() if field in removed)
    for key in removed:
        merged.pop(key, None)
        merged.get('evidence_clauses', {}).pop(key, None)
    if 'soft_fields' in merged:
        merged['soft_fields'] = [k for k in merged['soft_fields'] if k not in removed]
    for key, value in correction.items():
        if key == 'evidence_clauses':
            merged[key] = {**merged.get(key, {}), **value}
        elif key in ('soft_fields', 'clear_fields'):
            permitted = set(selected) | {FIELDS[k] for k in selected if k in FIELDS}
            merged[key] = [v for v in merged.get(key, ()) if v not in permitted] + list(value)
        else:
            if value is None:
                raise TaskCorrectionError('TASK.CORRECTION_NULL_NOT_CLEAR')
            merged[key] = value
    sets = {FIELDS[k] for k in FIELDS if merged.get(k) is not None}
    clears = {FIELDS.get(k, k) for k in merged.get('clear_fields', ())}
    if sets & clears:
        raise TaskCorrectionError('TASK.CORRECTION_SET_CLEAR_CONFLICT')
    return merged


def merge_task_correction(prepared, correction, *, message, current_binding,
        preference_state, actor_context, preflight_resolution, task_state=None):
    if not isinstance(prepared, PreparedTaskCorrection) or current_binding != prepared.binding:
        raise TaskCorrectionError('TASK.CORRECTION_STALE_BINDING')
    _check_binding(current_binding, message, preference_state, actor_context)
    if prepared.lane == 'task_context':
        _check_context_state(task_state, current_binding)
        if _context_guard_sha(task_state) != prepared.context_guard_sha256:
            raise TaskCorrectionError('TASK.CORRECTION_STALE_BINDING')
    if prepared.lane == 'required_budget_argument':
        rebuilt = (prepare_required_budget_argument(prepared.original_typed_base,
            message=message, binding=current_binding, preference_state=preference_state,
            actor_context=actor_context, actual_resolution=prepared.original_resolution,
            accepted_task=getattr(task_state, 'purpose', None), task_state=task_state,
            allow_commute=prepared.allow_commute) if task_state is not None else None)
        if rebuilt is None or rebuilt.scope_sha256 != prepared.scope_sha256:
            raise TaskCorrectionError('TASK.CORRECTION_STALE_BINDING')
    if (_sha(json.loads(prepared.base_json)) != prepared.original_base_sha256
            or _resolution_sha(prepared.original_resolution) != prepared.resolution_sha256
            or _sha(prepared.schema) != prepared.schema_sha256
            or _scope_sha(prepared) != prepared.scope_sha256):
        raise TaskCorrectionError('TASK.CORRECTION_CORRUPT_BASE')
    if isinstance(correction, str):
        correction = json.loads(correction, object_pairs_hook=_pairs)
    elif isinstance(correction, BaseModel):
        correction = correction.model_dump(mode='json', exclude_unset=True)
    validated = prepared.wire_model.model_validate(correction)
    if prepared.lane == 'task_context':
        original = prepared.original_typed_base.task_context
        if (validated.task_context.control == 'resume'
                or not {g.kind for g in validated.task_context.goals} <= {g.kind for g in original.goals}):
            raise TaskCorrectionError('TASK.CORRECTION_CONTEXT_SCOPE_EXPANSION')
        if prepared.classification == 'TASK.PURPOSE_NOT_CURRENT_USER_REQUEST':
            def fixed_fields(context):
                return {**context.model_dump(mode='json', exclude={'goals'}),
                    'goals': [goal.model_dump(mode='json', exclude={'quote', 'occurrence'})
                              for goal in context.goals]}
            if fixed_fields(validated.task_context) != fixed_fields(original):
                raise TaskCorrectionError('TASK.CORRECTION_CONTEXT_SCOPE_EXPANSION')
            from api.domain.rental_source_questions import source_question_topics
            if any(not set(source_question_topics(old.quote)) <= set(source_question_topics(new.quote))
                    for old, new in zip(original.goals, validated.task_context.goals, strict=True)):
                raise TaskCorrectionError('TASK.CORRECTION_SOURCE_QUESTION_OMISSION')
    delta = validated.model_dump(mode='json', exclude_unset=True)
    full = json.loads(prepared.base_json)
    for key, value in delta.items():
        if key == 'changes':
            full[key] = _expand_changes(full.get(key), value, prepared.permitted_arguments)
        else:
            full[key] = value
    from api.services.conversation_transport import decode_understanding_v2
    cls = type(prepared.original_typed_base)
    full = cls.model_validate(full)
    # This finite adapter has no independent source-selector authority.
    if prepared.lane != 'task_context':
        full, _ = _typed_base(full, prepared.allow_commute, message)
    step = decode_understanding_v2(full, message=message, preference_state=preference_state,
        actor_context=actor_context, owned_context=current_binding.owned_context)
    if prepared.lane == 'task_context' and prepared.classification == 'TASK.PURPOSE_NOT_CURRENT_USER_REQUEST':
        from api.domain.rental_progressive import source_quote_review_scopes
        originals = source_quote_review_scopes(prepared.original_typed_base.task_context, message=message)
        if originals is None or step.purpose is None or any(
                not old[0] <= goal.span[0] < goal.span[1] <= old[1]
                for old, goal in zip(originals, step.purpose.goals, strict=True)):
            raise TaskCorrectionError('TASK.CORRECTION_CONTEXT_SCOPE_EXPANSION')
    resolution = preflight_resolution(step.need_resolution) if step.need_resolution is not None else None
    if prepared.lane == 'required_budget_argument':
        # Accepted siblings may already be committed; resolve only the new
        # argument through the exact same owned provenance and strict writer.
        changes = RentalNeedChanges.model_validate(delta['changes'])
        execution = preflight_resolution(resolve_need_changes(changes, message,
            prior_state=preference_state, actor_context=actor_context,
            owned_context=current_binding.owned_context))
        if resolution is not None and resolution.rejected_targets:
            raise TaskCorrectionError('TASK.CORRECTION_PARENT_BINDING_REJECTED')
        if execution.accepted_action is not None:
            from api.domain.preference_evidence_contract import (
                current_literal_budget_argument,
            )
            # The ordinary writer intentionally accepts richer model-understood
            # monetary expressions. This optional prerequisite lane is narrower:
            # a current literal amount must independently support the proposal.
            # It never extracts a replacement value from a note or source.
            for op in execution.accepted_action.patch(preference_state.revision,
                    current_binding.message_id, message).operations:
                if not current_literal_budget_argument(op, message, actor_context=actor_context,
                        evidence_clause_index=changes.evidence_clauses.get('budget_ceiling_sgd')):
                    raise TaskCorrectionError('TASK.CORRECTION_REQUIRED_ARGUMENT_NOT_PROVEN')
        return TaskCorrectionResult(full, execution, execution.rejected_targets, execution.issues)
    if prepared.lane in {'typed_proposal', 'task_context'}:
        return TaskCorrectionResult(full, resolution,
            resolution.rejected_targets if resolution is not None else (),
            resolution.issues if resolution is not None else ())
    pending = set(prepared.pending_execution_targets)
    chosen = []
    if resolution is not None:
        for group in resolution.groups:
            targets = set(group.targets)
            if targets & pending:
                if not targets <= pending:
                    raise TaskCorrectionError('TASK.CORRECTION_PARTIALLY_APPLIED_GROUP')
                chosen.append(group)
            # Newly declared targets outside original scope must not be adopted.
            elif not targets <= set(prepared.original_resolution.declared_targets):
                raise TaskCorrectionError('TASK.CORRECTION_OUTSIDE_PENDING_SCOPE')
    covered = {t for g in chosen if not g.issues and g.action is not None for t in g.targets}
    remaining = tuple(sorted(pending - covered, key=lambda t: (t.field, t.action)))
    execution = NeedChangesResolution(merge_need_change_groups(chosen), tuple(chosen),
        prepared.pending_execution_targets, remaining,
        tuple(issue for g in chosen for issue in g.issues))
    # Delta is independently checked by the exact same writer, not full-action reuse.
    execution = preflight_resolution(execution)
    return TaskCorrectionResult(full, execution, execution.rejected_targets, execution.issues)
