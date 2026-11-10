"""Native functions <-> provider-independent consultation actions."""
import json
from dataclasses import dataclass
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from api.config import settings
from api.domain.conversation_agent import (
    AgentStep,
    CheckCommute,
    CompareCommutes,
    FinalAnswer,
    LookupPlace,
    ReadHome,
    SearchHomes,
)
from api.domain.journeys import PlanJourney
from api.domain.rental_need_changes import (
    ConversationWireStep,
    LegacyConversationWireStep,
    NeedChangesResolution,
    RentalNeedArgumentError,
    RentalNeedChanges,
    business_action,
    resolve_need_changes,
)
from api.domain.rental_progressive import (
    BoundTaskControlV2,
    RentalTaskContext,
    RentalTaskContextV2,
    RentalTaskProposalV2,
    TaskProposalBindingError,
    bind_task_proposal_v2,
)
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.llm.diagnostics import validation_issues
from api.llm.schema_annotations import validation_schema
from api.llm.schema_factorization import factor_schema
from api.services.rental_chat_feedback import ChatListingFeedback

TASK_CONTEXT_VERSION = 'rental-task-context-v1'
TASK_CONTEXT_VERSION_V2 = 'rental-task-context-v2'


class TaskConversationWireStep(ConversationWireStep):
    task_context: RentalTaskContext | None = Field(default=None, exclude=True)


class TaskLegacyConversationWireStep(LegacyConversationWireStep):
    task_context: RentalTaskContext | None = Field(default=None, exclude=True)


class TaskFinalAnswer(FinalAnswer):
    task_context: RentalTaskContext | None = Field(default=None, exclude=True)



class TaskLegacyUnderstandingV2(BaseModel):
    """The explicit NONNATIVE schema: meaning + existing business arguments.

    Not a tool registry, execution permission or canonical provenance proof.
    The first accepted context is required by the server, not invented here.
    """
    model_config = ConfigDict(extra='forbid')
    feedback_enabled: ClassVar[bool] = False

    @classmethod
    def model_json_schema(cls, *args, **kwargs):
        # Reuse the serving projection without dropping descriptions or any
        # validation constraint. Runtime defaults and V1 exports are unchanged.
        schema = super().model_json_schema(*args, **kwargs)
        if not cls.feedback_enabled:
            schema.get('properties', {}).pop('reject_listing', None)
            schema.get('$defs', {}).pop('ChatListingFeedback', None)
        # V2 has one owner for goals and execution control: task_context.
        # Keep the compatibility reader for old persisted proposals, but do not
        # ask a new model to emit V1 controls inside its independent need delta.
        changes = schema.get('$defs', {}).get('RentalNeedChanges', {})
        legacy = {'save_only_quote', 'resume_search_quote', 'response_request_quote'}
        for name in legacy:
            changes.get('properties', {}).pop(name, None)
        if 'required' in changes:
            changes['required'] = [name for name in changes['required'] if name not in legacy]
        return validation_schema(schema)

    reject_listing: ChatListingFeedback | None = Field(default=None,
        description='Explicit current rejection of one owned_displayed_sources listing; persist before finding alternatives. Omit for questions, quotations, hypothetical examples, and ambiguous references.')

    task_context: RentalTaskProposalV2 | None = Field(default=None,
        description="personal_comparison includes listing-origin commute references. journey is a separate point-to-point trip requiring its own arguments; never invent an origin.")
    changes: RentalNeedChanges | None = Field(default=None,
        description="Propose supported current renter needs in their typed fields with exact evidence_clauses; do not put a supported budget or people count only in notes. Notes are unverified context, not saved needs. Never invent omitted values, fields or goals.")
    place: LookupPlace | None = Field(default=None,
        description="Optional existing destination lookup arguments, not permission or a tool chain. query must exactly match the one saved destination; at most two grounded full-name search_queries. Server/provider identity validation and original call limits still apply.")
    reply: str | None = Field(default=None, max_length=4000)


class TaskUnderstandingV2(TaskLegacyUnderstandingV2):
    journey: PlanJourney | None = Field(default=None,
        description="Separate trip arguments, not listing commute fields. Omitted endpoints reuse only owned temporary trip context; otherwise ask, never invent.")


class TaskFeedbackUnderstandingV2(TaskUnderstandingV2):
    feedback_enabled: ClassVar[bool] = True


class TaskLegacyFeedbackUnderstandingV2(TaskLegacyUnderstandingV2):
    feedback_enabled: ClassVar[bool] = True


def understanding_model(*, allow_commute, allow_feedback=False):
    if allow_feedback:
        return TaskFeedbackUnderstandingV2 if allow_commute else TaskLegacyFeedbackUnderstandingV2
    return TaskUnderstandingV2 if allow_commute else TaskLegacyUnderstandingV2


class TaskFinalAnswerV2(FinalAnswer):
    task_context: RentalTaskProposalV2 | None = Field(default=None, exclude=True)


class TaskPresentationV2(FinalAnswer):
    """Presentation contract: no purpose, control or requirement mutation.

    Historical TaskFinalAnswerV2 remains readable by compatibility consumers;
    live presentation uses this smaller schema and rejects extra fields.
    """


@dataclass(frozen=True)
class TaskUnderstandingStepV2:
    purpose: RentalTaskContextV2 | None
    calls: tuple
    draft: AgentStep | None
    need_resolution: NeedChangesResolution | None = None
    bound_control: BoundTaskControlV2 | None = None
    original_typed_base: TaskLegacyUnderstandingV2 | None = None
    validation_resolution: NeedChangesResolution | None = None
    rejected_goal_issues: tuple[dict, ...] = ()


class TaskUnderstandingRejectionV2(LLMRuntimeError):
    """Only a typed, independently bound control can survive goal rejection.

    It is not a successful understanding. The lifecycle may apply a pause,
    never a resume, only under its same-owner/message/epoch control reducer.
    """
    def __init__(self, *, bound_control, validation_issues, generation=None, typed_base=None,
            context_correction_base=None):
        super().__init__(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=validation_issues, generation=generation)
        self.bound_control = bound_control
        # Server-only structural model, never reconstructed from rejected JSON.
        self.typed_base = typed_base
        # Structural candidate only, deliberately NOT a provenance-bound parent.
        self.context_correction_base = context_correction_base


def decode_understanding_v2(value, *, message, preference_state=None, pending_input=None,
        actor_context=None, owned_context=None):
    """One same-call business decoder; does not compile tools or infer needs."""
    if isinstance(value, dict):
        value = TaskUnderstandingV2.model_validate(value)
    if not isinstance(value, (TaskLegacyUnderstandingV2, TaskFinalAnswerV2, TaskPresentationV2)):
        raise TypeError('TASK.V2_COMPACT_RESPONSE_REQUIRED')
    if isinstance(value, TaskLegacyUnderstandingV2) and value.changes is not None:
        legacy = {'save_only_quote': None, 'resume_search_quote': None, 'response_request_quote': None}
        if any(getattr(value.changes, name) is not None for name in legacy):
            # Compatibility parsing is not control authority. New V2 execution
            # consumes only the separately bound task_context; legacy duplicate
            # fields cannot make independent needs one atomic global-control
            # operation or silently resume paused discovery. Raw model evidence
            # is recorded before this server-side projection.
            value = value.model_copy(update={'changes': value.changes.model_copy(update=legacy)})
    proposal = getattr(value, 'task_context', None)
    from api.domain.rental_progressive import bind_task_control_v2
    try:
        bound_control = bind_task_control_v2(proposal, message=message) if proposal is not None else None
    except TaskProposalBindingError as exc:
        raise TaskUnderstandingRejectionV2(bound_control=None,
            context_correction_base=value if isinstance(value, TaskLegacyUnderstandingV2) else None,
            validation_issues=({'path': exc.path, 'reason': exc.code},)) from exc
    rejected_goal_issues = ()
    try:
        purpose = bind_task_proposal_v2(proposal, message=message) if proposal is not None else None
    except TaskProposalBindingError as exc:
        # Only a structurally typed CURRENT needs component can survive an
        # unrelated goal-origin rejection. No partial resume, old quote, place
        # or journey argument acquires authority from this separation.
        bound, rejected = [], []
        if (isinstance(value, TaskLegacyUnderstandingV2) and value.changes is not None
                and proposal is not None and proposal.control != 'resume'):
            for index, goal in enumerate(proposal.goals):
                try:
                    one = bind_task_proposal_v2(proposal.model_copy(update={'goals': (goal,)}), message=message)
                except TaskProposalBindingError as issue:
                    rejected.append({'path': f'task_context.goals.{index}.quote', 'reason': issue.code})
                else:
                    bound.extend(one.goals)
        if not any(goal.kind == 'needs' for goal in bound) or not rejected:
            from api.domain.rental_progressive import source_quote_review_scopes
            source_review_base = (value if isinstance(value, TaskLegacyUnderstandingV2)
                and value.changes is None and value.place is None
                and getattr(value, 'journey', None) is None and proposal is not None
                and exc.code == 'TASK.PURPOSE_NOT_CURRENT_USER_REQUEST'
                and source_quote_review_scopes(proposal, message=message) is not None else None)
            raise TaskUnderstandingRejectionV2(bound_control=bound_control,
                context_correction_base=source_review_base,
                validation_issues=({'path': exc.path, 'reason': exc.code},)) from exc
        purpose = RentalTaskContextV2(version=TASK_CONTEXT_VERSION_V2, goals=tuple(bound),
            control=proposal.control, control_quote=proposal.control_quote,
            control_span=bound_control.span if bound_control is not None else None)
        rejected_goal_issues = tuple(rejected)
    if (isinstance(value, TaskLegacyUnderstandingV2) and purpose is not None
            and any(goal.kind == 'journey' for goal in purpose.goals)
            and getattr(value, 'journey', None) is None):
        # No lexical suppression of a possibly independent trip. A listing
        # reference needs no standalone goal; an actual trip needs arguments
        # (which may explicitly reuse owned temporary endpoints).
        raise TaskUnderstandingRejectionV2(bound_control=bound_control, typed_base=value,
            validation_issues=({'path': 'journey', 'reason': 'TASK.JOURNEY_SCOPE_UNRESOLVED',
                'guidance': 'Listing-reference commutes belong to personal_comparison. For a separate trip provide journey arguments or ask for missing endpoints; never invent an origin.'},))
    calls = []
    resolution = None
    if isinstance(value, TaskLegacyUnderstandingV2):
        if value.changes is not None:
            try:
                resolution = resolve_need_changes(value.changes, message,
                    prior_state=preference_state, pending_input=pending_input,
                    **({'actor_context': actor_context, 'owned_context': owned_context}
                        if actor_context is not None else {}))
            except RentalNeedArgumentError as exc:
                # A malformed need envelope grants no values or execution,
                # but cannot erase an independently bound current pause.
                raise TaskUnderstandingRejectionV2(bound_control=bound_control,
                    validation_issues=({'path': exc.path, 'reason': exc.code},)) from exc
            if resolution.accepted_action is not None:
                calls.append(resolution.accepted_action)
        if value.place is not None and not rejected_goal_issues:
            calls.append(value.place)
        if getattr(value, 'journey', None) is not None and not rejected_goal_issues:
            calls.append(value.journey)
        draft = AgentStep(action='answer', reply=value.reply) if value.reply and value.reply.strip() else None
    else:
        draft = AgentStep(action='answer', **value.model_dump())
    return TaskUnderstandingStepV2(purpose=purpose, calls=tuple(calls), draft=draft,
        need_resolution=resolution, bound_control=bound_control,
        original_typed_base=value if isinstance(value, TaskLegacyUnderstandingV2) else None,
        validation_resolution=resolution, rejected_goal_issues=rejected_goal_issues)


def _v2_tool_specs(*, final_only, allow_commute, observed_sources, observed_listing_ids, allow_feedback=False):
    if final_only:
        schema = grounding_schema(TaskPresentationV2, sources=observed_sources, listing_ids=observed_listing_ids)
        name, description = 'respond', 'Present actual observed evidence only. Goals, permissions and needs are immutable in this phase.'
    else:
        schema = understanding_model(allow_commute=allow_commute, allow_feedback=allow_feedback).model_json_schema()
        name, description = 'understand_task', 'Propose current user goals with exact quotes (occurrence only for repeats), actual typed changes/notes and optional wording. Server binds provenance and advances permitted dependencies; do not propose spans or executable tool chains.'
    return [{'type': 'function', 'function': {'name': name, 'description': description,
        'parameters': factor_schema(validation_schema(schema))}}]


def _native_step_v2(generation, *, message, preference_state, pending_input,
        actor_context=None, owned_context=None):
    try:
        raw = json.loads(generation.content)
        calls = raw.get('tool_calls') if isinstance(raw, dict) else None
        if not isinstance(calls, list) or len(calls) != 1:
            raise ValueError('TASK.V2_SINGLE_UNDERSTANDING_REQUIRED')
        call = calls[0]
        if not isinstance(call.get('id'), str) or not call['id']:
            raise ValueError('TASK.V2_CALL_ID_REQUIRED')
        function = call['function']
        model = TaskUnderstandingV2 if function['name'] == 'understand_task' else TaskPresentationV2 if function['name'] == 'respond' else None
        if model is None:
            raise ValueError('TASK.V2_COMPACT_RESPONSE_REQUIRED')
        value = model.model_validate_json(function['arguments'])
        step = decode_understanding_v2(value, message=message,
            preference_state=preference_state, pending_input=pending_input,
            actor_context=actor_context, owned_context=owned_context)
        normalized = {'role': 'assistant', 'content': raw.get('content') or '',
            'tool_calls': [{'id': call['id'], 'type': 'function',
                'function': {'name': function['name'], 'arguments': function['arguments']}}]}
        return step, normalized, [call['id']]
    except TaskUnderstandingRejectionV2 as exc:
        exc.generation = generation
        raise
    except TaskProposalBindingError as exc:
        issues = ({'path': exc.path, 'reason': exc.code},)
    except RentalNeedArgumentError as exc:
        issues = ({'path': exc.path, 'reason': exc.code},)
    except ValidationError as exc:
        issues = validation_issues(exc, model)
    except (ValueError, KeyError, TypeError, AttributeError):
        issues = ({'path': 'native_tool_calls', 'reason': 'invalid_typed_action'},)
    raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE, validation_issues=issues, generation=generation)


def task_context_enabled(release):
    version = release.policy.get('conversation_task_context_version')
    if version is not None and version not in {TASK_CONTEXT_VERSION, TASK_CONTEXT_VERSION_V2}:
        raise ValueError('TASK.UNSUPPORTED_PROTOCOL_VERSION')
    return version in {TASK_CONTEXT_VERSION, TASK_CONTEXT_VERSION_V2}


NATIVE_TOOLS = {
    'update_requirements': ('preferences.propose', RentalNeedChanges,
        'Record ONLY this message\'s explicit rental needs/changes. Named business parameters: occupants, rental_mode, budget_ceiling_sgd, school/workplace, etc. Preserve unspecified needs. For an explicit restart/resume request use resume_search_quote; ordinary edits and source questions keep pause. Whole unit has no room_privacy. Use context_clause_indices for exact concerns. Hypothetical prices do not edit requirements.'),
    'search_listings': ('listings.search', SearchHomes,
        'Search real inventory using staged requirements, no arbitrary filters. A destination is not a verified proximity filter. Unknown facts are not satisfied.'),
    'read_listing': ('listings.detail', ReadHome,
        'Read a current search candidate description, facts and nearby evidence. While paused, an explicit request to check an old ad may read owned historical source IDs only, without new discovery or routes and without resuming search.'),
    'lookup_place': ('places.lookup', LookupPlace,
        'Resolve the ORIGINAL saved place query using OneMap. For an abbreviation supply up to2 search_queries with plausible full names, not coordinates. The provider validates names/addresses; trusted results are shared with housing retrieval and routes. Do this BEFORE search for an unfamiliar/unresolved destination. Multiple distinct campuses remain ambiguous.'),
    'plan_journey': ('journey.plan', PlanJourney, 'Calculate a temporary point-to-point trip without listing IDs, saved rental destinations or a housing search. Reuse previous trip endpoints when omitted. Quote user evidence for normalized names/confirmations. Do not modify rental requirements. Ground itinerary descriptions and minutes in returned evidence.'),
    'compare_commutes': ('commute.compare', CompareCommutes, 'Compare up to four exact observed listing_ids that you intend to display. Choose compatible party/price offers first. Empty listing_ids instead scans ranked pool using offset/next_offset. Each observation has its own source; unexamined is not unsuitable. Defaults: NUS Kent Ridge University Hall reference and public transport, unless explicitly overridden.'),
    'check_commute': ('commute.check', CheckCommute,
        'Check one observed candidate against a saved destination using existing precise geo and route services. No arbitrary coordinates. Uses validated staged needs without committing them; the existing version fence still applies. Missing endpoints or provider configuration produce no minutes; disclose the returned scenario. Numeric route clauses require a verified_measurement travel_reference with the exact source and reported minutes.'),
    'respond': (None, FinalAnswer,
        'Finish naturally. Cite only actually returned source-N IDs. Select at most3 observed listing IDs if useful. No invented prices, matches or journey minutes.'),
}


def rejected_housing_update(generation):
    """Compatibility predicate; rejected business targets do not require search."""
    from api.domain.rental_update_obligation import rejected_targets
    return bool(rejected_targets(generation))



def rejected_understanding_targets(generation):
    """Mechanical visible v2 envelope adapter; existing targets remain sole parser.

    Never bind values or infer a missing/truncated changes request. Undecodable
    output remains unavailable; the lifecycle separately retains that blocker.
    """
    from api.domain.rental_update_obligation import (
        UpdateTarget,
        action_targets,
        rejected_targets,
    )
    targets = set(rejected_targets(generation))
    if generation is None:
        return ()
    try:
        raw = json.loads(generation.content)
    except (TypeError, ValueError):
        return tuple(targets)
    if not isinstance(raw, dict):
        return tuple(targets)
    envelopes = [raw]
    for call in raw.get('tool_calls', ()) if isinstance(raw.get('tool_calls', ()), list) else ():
        function = call.get('function', {}) if isinstance(call, dict) else {}
        if not isinstance(function, dict) or function.get('name') != 'understand_task':
            continue
        try:
            envelope = json.loads(function.get('arguments', '{}'))
        except (TypeError, ValueError):
            continue
        if isinstance(envelope, dict):
            envelopes.append(envelope)
    for envelope in envelopes:
        changes = envelope.get('changes')
        if isinstance(changes, dict):
            targets.update(action_targets(changes))
        elif changes is not None:
            targets.add(UpdateTarget(field='unknown', action='unknown'))
    return tuple(sorted(targets, key=lambda item: (item.field, item.action)))


def conversation_interaction(allow_commute):
    from api.platform.capabilities import InteractionContract
    route_tools = {"journey.plan", "commute.compare", "commute.check"}
    return InteractionContract(module="rental", executable_tools=tuple(
        tool for tool, _, _ in NATIVE_TOOLS.values()
        if tool and (allow_commute or tool not in route_tools)))


def native_enabled(release):
    endpoint = release.primary
    identity = endpoint.base_url.rstrip('/') + '#' + endpoint.model
    qualified = {s.strip() for s in settings.RENTAL_AGENT_NATIVE_QUALIFIED_ENDPOINTS.split(',') if s.strip()}
    return bool(settings.RENTAL_AGENT_NATIVE_TOOLS_ENABLED
        and not endpoint.capabilities.get('chatgpt_plan')
        and (identity in qualified or (release.managed and endpoint.capabilities.get('tools'))))


def grounding_schema(model, *, sources=(), listing_ids=()):
    """Advertise exact observed handles without weakening runtime provenance checks."""
    schema=model.model_json_schema()
    for field,values in (("citations",sources),("listing_ids",listing_ids)):
        prop=schema.get("properties",{}).get(field)
        if prop is None:
            continue
        allowed=sorted({str(value) for value in values})
        if allowed:
            if field == "listing_ids" and len(allowed) > 24:
                # Discovery already carries these UUIDs. Avoid repeating a large
                # catalog in every response schema; UUID shape and the exact
                # observed/current/source runtime checks remain mandatory.
                prop["description"] = "Only exact listing_id UUIDs from observed candidate_index/listings. Server validates current search, visibility and cited source ownership."
            else:
                prop.setdefault("items",{})["enum"]=allowed
        else:
            prop["maxItems"]=0
    return schema


def native_tool_specs(*, final_only=False, allow_commute=False, observed_sources=(), observed_listing_ids=(), task_context=False, allow_feedback=False):
    if task_context == TASK_CONTEXT_VERSION_V2:
        return _v2_tool_specs(final_only=final_only, allow_commute=allow_commute, allow_feedback=allow_feedback,
            observed_sources=observed_sources, observed_listing_ids=observed_listing_ids)
    specs = []
    for name, (_, model, description) in NATIVE_TOOLS.items():
        if name in {'check_commute', 'compare_commutes', 'plan_journey'} and not allow_commute:
            continue
        if final_only and name != 'respond':
            continue
        schema = (grounding_schema(model, sources=observed_sources, listing_ids=observed_listing_ids)
                  if name=="respond" else model.model_json_schema())
        schema.get('properties', {}).pop('tool', None)
        schema['required'] = [k for k in schema.get('required', []) if k != 'tool']
        if task_context:
            context_schema = RentalTaskContext.model_json_schema()
            schema.setdefault('$defs', {}).update(context_schema.pop('$defs', {}))
            schema.setdefault('properties', {})['task_context'] = context_schema
            schema['properties']['task_context']['description'] = (
                'Owned current user task purpose, separate from preferences and tool permission. '
                'Supply on the first action/answer in this turn; repeat unchanged or omit after acceptance. '
                'Exact quote/span; quoted, hypothetical or denied statements cannot authorize execution.')
        specs.append({'type': 'function', 'function': {
            'name': name, 'description': description, 'parameters': schema}})
    return specs


def native_step(generation, *, message='', preference_state=None, pending_input=None, task_context=False,
        actor_context=None, owned_context=None):
    """Typed business arguments become canonical actions without language repair."""
    if task_context == TASK_CONTEXT_VERSION_V2:
        return _native_step_v2(generation, message=message,
            preference_state=preference_state, pending_input=pending_input,
            actor_context=actor_context, owned_context=owned_context)
    try:
        raw = json.loads(generation.content)
        if not isinstance(raw, dict):
            raise TypeError('native message must be an object')
        calls = raw.get('tool_calls') or []
        if not calls:
            raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
                validation_issues=({'path':'native_tool_calls','reason':'typed_response_required'},),
                generation=generation)
        parsed, ids, final, purpose = [], [], None, None
        for call in calls:
            function = call['function']
            name = function['name']
            tool, model, _ = NATIVE_TOOLS[name]
            data = json.loads(function['arguments'])
            if task_context:
                proposal = data.pop('task_context', None)
                if proposal is not None:
                    proposal = RentalTaskContext.model_validate(proposal)
                    if purpose is not None and purpose != proposal:
                        raise ValueError('contradictory task contexts')
                    purpose = proposal
            if 'tool' in data:
                raise ValueError('native arguments must not override tool identity')
            try:
                if name == 'respond':
                    final = FinalAnswer.model_validate(data)
                else:
                    value = (business_action(RentalNeedChanges.model_validate(data),message,prior_state=preference_state,pending_input=pending_input)
                             if name == 'update_requirements'
                             else model.model_validate({**data, 'tool': tool}))
                    parsed.append(value)
                    ids.append(call['id'])
            except ValidationError as exc:
                raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
                    validation_issues=validation_issues(exc, model), generation=generation) from exc
        if final is not None:
            if len(calls) != 1:
                raise ValueError('mixed answer and tool calls')
            step = AgentStep(action='answer', **final.model_dump())
            step._task_context = purpose
            return step, raw, []
        if len(set(ids)) != len(ids) or any(not isinstance(i, str) or not i for i in ids):
            raise ValueError('invalid tool call identity')
        normalized = {'role': 'assistant', 'content': raw.get('content') or '',
            'tool_calls': [{'id': c['id'], 'type': 'function', 'function': c['function']} for c in calls]}
        step = AgentStep(action='tools', calls=parsed)
        step._task_context = purpose
        return step, normalized, ids
    except RentalNeedArgumentError as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({"path": exc.path,"reason":exc.code},),
            generation=generation) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({'path': 'native_tool_calls', 'reason': 'invalid_typed_action'},),
            generation=generation) from exc


def json_step(generated, *, message, preference_state=None, pending_input=None, task_context=False,
        actor_context=None, owned_context=None):
    from api.domain.rental_need_changes import ConversationWireStep
    try:
        value = generated.value
        if task_context == TASK_CONTEXT_VERSION_V2:
            return decode_understanding_v2(value, message=message,
                preference_state=preference_state, pending_input=pending_input,
                actor_context=actor_context, owned_context=owned_context)
        step = (value.canonical(message, prior_state=preference_state, pending_input=pending_input)
            if isinstance(value, ConversationWireStep) else
            AgentStep(action='answer', **value.model_dump()) if isinstance(value, FinalAnswer) else
            AgentStep.model_validate(value))
        if task_context:
            step._task_context = getattr(value, 'task_context', None)
        return step
    except TaskUnderstandingRejectionV2 as exc:
        exc.generation = generated.generation
        raise
    except TaskProposalBindingError as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({'path': exc.path, 'reason': exc.code},), generation=generated.generation) from exc
    except ValidationError as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=validation_issues(exc, ConversationWireStep), generation=generated.generation) from exc
    except RentalNeedArgumentError as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({"path":exc.path,"reason":exc.code},),
            generation=generated.generation) from exc
    except (ValueError, TypeError) as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({'path': 'calls', 'reason': 'conflicting_business_arguments'},),
            generation=generated.generation) from exc


def decode_task_correction_v2(value, *, prepared, current_binding, message,
        preference_state, actor_context, owned_context, preflight_resolution,
        pending_input=None, task_state=None):
    """Untrusted correction -> original full decoder -> bounded execution delta.

    The prepared scope is server-only. Schema membership never substitutes for
    the original purpose, actor, source or writer checks. In the pending lane
    only the merger's unresolved whole-group delta can become a preference call.
    """
    from api.domain.conversation_agent import UpdatePreferences
    from api.services.rental_task_correction import merge_task_correction
    result = merge_task_correction(prepared, value, message=message,
        current_binding=current_binding, preference_state=preference_state,
        actor_context=actor_context, preflight_resolution=preflight_resolution,
        task_state=task_state)
    step = decode_understanding_v2(result.merged_understanding, message=message,
        preference_state=preference_state, pending_input=pending_input,
        actor_context=actor_context, owned_context=owned_context)
    calls = tuple(call for call in step.calls if not isinstance(call, UpdatePreferences))
    resolution = result.execution_resolution
    if resolution is not None and resolution.accepted_action is not None:
        calls = (resolution.accepted_action, *calls)
    from dataclasses import replace
    return replace(step, calls=calls, need_resolution=resolution,
        validation_resolution=preflight_resolution(step.need_resolution) if step.need_resolution is not None else None)


def _unique_correction_members(pairs):
    value={}
    for key,item in pairs:
        if key in value:
            raise ValueError('TASK.CORRECTION_DUPLICATE_MEMBER')
        value[key]=item
    return value


def native_task_correction_v2(generation, **kwargs):
    """The same one understand_task envelope, with server-prepared arguments."""
    try:
        raw=json.loads(generation.content,object_pairs_hook=_unique_correction_members)
        calls=raw.get('tool_calls') if isinstance(raw,dict) else None
        if not isinstance(calls,list) or len(calls)!=1:
            raise ValueError('TASK.V2_SINGLE_UNDERSTANDING_REQUIRED')
        call=calls[0]
        function=call['function']
        if (not isinstance(call.get('id'),str) or not call['id']
                or function['name']!='understand_task' or not isinstance(function['arguments'],str)):
            raise ValueError('TASK.V2_COMPACT_RESPONSE_REQUIRED')
        step=decode_task_correction_v2(function['arguments'],**kwargs)
        normalized={'role':'assistant','content':raw.get('content') or '',
            'tool_calls':[{'id':call['id'],'type':'function','function':{
                'name':'understand_task','arguments':function['arguments']}}]}
        return step,normalized,[call['id']]
    except TaskUnderstandingRejectionV2 as exc:
        exc.generation=generation
        raise
    except ValidationError as exc:
        issues=validation_issues(exc,kwargs['prepared'].wire_model)
    except (ValueError,KeyError,TypeError,AttributeError):
        issues=({'path':'task_correction','reason':'invalid_typed_correction'},)
    raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        validation_issues=issues,generation=generation)
