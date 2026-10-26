"""Native functions <-> provider-independent consultation actions."""
import json

from pydantic import ValidationError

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
    RentalNeedArgumentError,
    RentalNeedChanges,
    business_action,
)
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.llm.diagnostics import validation_issues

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


def native_tool_specs(*, final_only=False, allow_commute=False, observed_sources=(), observed_listing_ids=()):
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
        specs.append({'type': 'function', 'function': {
            'name': name, 'description': description, 'parameters': schema}})
    return specs


def native_step(generation, *, message='', preference_state=None, pending_input=None):
    """Typed business arguments become canonical actions without language repair."""
    try:
        raw = json.loads(generation.content)
        if not isinstance(raw, dict):
            raise TypeError('native message must be an object')
        calls = raw.get('tool_calls') or []
        if not calls:
            raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
                validation_issues=({'path':'native_tool_calls','reason':'typed_response_required'},),
                generation=generation)
        parsed, ids, final = [], [], None
        for call in calls:
            function = call['function']
            name = function['name']
            tool, model, _ = NATIVE_TOOLS[name]
            data = json.loads(function['arguments'])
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
            return AgentStep(action='answer', **final.model_dump()), raw, []
        if len(set(ids)) != len(ids) or any(not isinstance(i, str) or not i for i in ids):
            raise ValueError('invalid tool call identity')
        normalized = {'role': 'assistant', 'content': raw.get('content') or '',
            'tool_calls': [{'id': c['id'], 'type': 'function', 'function': c['function']} for c in calls]}
        return AgentStep(action='tools', calls=parsed), normalized, ids
    except RentalNeedArgumentError as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({"path": exc.path,"reason":exc.code},),
            generation=generation) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({'path': 'native_tool_calls', 'reason': 'invalid_typed_action'},),
            generation=generation) from exc


def json_step(generated, *, message, preference_state=None, pending_input=None):
    from api.domain.rental_need_changes import ConversationWireStep
    try:
        return (generated.value.canonical(message,prior_state=preference_state,pending_input=pending_input) if isinstance(generated.value, ConversationWireStep)
                else AgentStep.model_validate(generated.value))
    except ValidationError as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=validation_issues(exc, ConversationWireStep), generation=generated.generation) from exc
    except RentalNeedArgumentError as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({"path":exc.path,"reason":exc.code},),
            generation=generated.generation) from exc
    except ValueError as exc:
        raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            validation_issues=({'path': 'calls', 'reason': 'conflicting_business_arguments'},),
            generation=generated.generation) from exc
