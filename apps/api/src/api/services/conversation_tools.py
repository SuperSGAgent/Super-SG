"""Allowlisted read tools and staged proposals, without semantic supplementation."""
from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from uuid import UUID

from api.domain.advisor_ranking import rank_search_result
from api.domain.conversation_agent import (
    CheckCommute,
    CompareCommutes,
    ContextNote,
    LookupPlace,
    ReadHome,
    SearchHomes,
    UpdatePreferences,
)
from api.domain.conversation_language import response_language
from api.domain.journeys import JourneyEndpoint, JourneyState, PlanJourney
from api.domain.listing_claims import assess_listing_claims
from api.domain.place_information import place_search_name
from api.domain.preference_identity import state_identity
from api.domain.preferences import (
    PreferenceField,
    PreferenceOperation,
    PreferencePatch,
    RentalProfile,
    apply_preference_patch,
)
from api.domain.rental_user_choices import user_choice_projection_scope
from api.domain.requirement_semantics import entity_pattern
from api.domain.room_offer import private_room_default
from api.domain.search import ListingSearchRequest
from api.enrichment.providers import OneMapAddressProvider
from api.services.rental_search import search_request_for_preferences
from api.services.search import search_listings
from api.services.search_locality import resolve_owned_locality


def model_state_view(state):
    """Compact semantic read view; original provenance remains in PostgreSQL."""
    from api.domain.cooking_need import effective_cooking_minimum
    from api.domain.feedback_context import feedback_context
    return {"revision": state.revision, "profile": state.profile.value,
        "effective_cooking_minimum": effective_cooking_minimum(state),
        **({"task_feedback": feedback_context(state)} if state.consultation.listing_feedback.revision else {}),
        "values": [{"field": v.field.value, "value": v.value, "strength": v.strength.value,
                    "importance": v.importance.value, "quote": v.evidence_text}
                   for v in state.values],
        "pending_clarifications": [p.model_dump(mode="json") for p in state.pending_clarifications],
        "acknowledgements": [a.model_dump(mode="json") for a in state.consultation.acknowledgements]}


def grounded_destination_refinement(op, prior, *, reset):
    """Validate a model-selected refinement, never synthesize an entity.

    Both components must exist: the exact prior value of THIS destination and
    a contiguous new literal in the current user evidence. Residence fields,
    resets, aliases, omitted parent names and arbitrary token unions are excluded.
    The original field provenance remains in the immutable earlier turn.
    """
    if reset or op.field not in {
        PreferenceField.DESTINATION_SCHOOL,
        PreferenceField.DESTINATION_WORKPLACE,
        PreferenceField.DESTINATION_FREQUENT,
    } or op.field not in prior:
        return False
    parent = prior[op.field].value
    if not isinstance(parent, str):
        return False
    value = op.value.strip()
    prefix = parent.strip() + " "
    if not value.casefold().startswith(prefix.casefold()):
        return False
    detail = value[len(prefix):].strip()
    return bool(detail and re.search(entity_pattern(detail), op.evidence_text or "", re.IGNORECASE))


class ConversationTools:
    """One request-local staging area. No preference writes before final commit."""

    def __init__(self, context, *, message, message_id, user_id=None, task_id=None, allow_commute=False, task_protocol=False):
        self.task_protocol = task_protocol
        self.task_state = None
        self.allow_commute = allow_commute
        self.user_id, self.task_id = user_id, task_id
        self.pending_input = context.pending_input
        self.recovered_input = None
        self.original = context.preferences
        self.state = context.preferences
        self.message, self.message_id = message, message_id
        self.patch = PreferencePatch(base_revision=self.original.revision)
        self.profile = None
        self.notes = {n.id: n for n in context.notes}
        self.search_request = self.search_result = self.search_identity = None
        self.search_is_partial = False
        self.journey = context.journey
        self.user_reports = tuple(m["content"] for m in context.recent_dialogue if m["role"] == "user") + (message,)
        self.language_reports = self.user_reports
        self.response_language = response_language(self.language_reports)
        self.reset_response_language = response_language((message,))
        self.route_refs = {}
        self.sources = {}
        self.source_listing_ids = {}
        self.observed_listing_ids = set()
        self.observations = {}
        self.context_reset = False
        self.reset_reduction_scope = None
        self.comparison_providers = None
        self.comparison_seconds_budget = 25.0
        self.comparison_deadline = None
        self.comparison_control = None
        self.comparison_history = context.comparison_history
        self.context_epoch_start_turn = context.epoch_start_turn
        self.discovery_history = context.discovery_history
        self.route_admission = {}
        self._decision_cache = {}
        self.eligibility_answers = ()
        self.exploration_stop_reason = None
        self.exploration_extended = False
        from api.domain.rental_followthrough import (
            continued_comparison_requested,
            explicit_more_options,
            rationale_request_goal,
        )
        self.response_goal = None if task_protocol else rationale_request_goal(message)
        self.comparison_continuation = False if task_protocol else continued_comparison_requested(message)
        self.discovery_advance = False if task_protocol else explicit_more_options(message)
        # Context was loaded through the owned task/epoch fence. Historical IDs
        # authorize revalidation, never bypass the current search or publication.
        self.historical_listing_ids = {UUID(r["listing_id"])
                                       for r in context.historical_candidate_refs}
        self.baseline_listing_ids = tuple(UUID(r["listing_id"])
            for r in context.historical_candidate_refs if r.get("previously_selected") == "true")

    def journey_input(self, call):
        prior = self.journey or JourneyState()
        updates = {}
        for name in ("origin", "destination"):
            query = getattr(call, name)
            if query is None:
                continue
            old = getattr(prior, name)
            if old is not None and query == old.query:
                continue
            quote = getattr(call, name + "_evidence")
            if quote is None:
                match = next((m for text in self.user_reports
                    if (m := re.search(re.escape(query), text, re.IGNORECASE))), None)
                quote = match.group(0) if match else query
            if not any(quote in text for text in self.user_reports):
                raise ValueError("JOURNEY.ENDPOINT_EVIDENCE_NOT_IN_OWNED_DIALOGUE")
            updates[name] = JourneyEndpoint(query=query, evidence_quote=quote)
        for name in ("mode", "time_semantics", "travel_at"):
            if getattr(call, name) is not None:
                updates[name] = getattr(call, name)
        return JourneyState.model_validate(prior.model_dump() | updates)

    def parameters(self, call):
        if isinstance(call, PlanJourney):
            return {"journey": self.journey_input(call).model_dump(mode="json")}

        if isinstance(call, UpdatePreferences):
            patch, _ = self.proposed_patch(call)
            return {"patch": patch.model_dump(mode="json"), "proposed_profile":
                    call.profile.value if call.profile else None}
        if isinstance(call, CompareCommutes):
            return {"offset": call.offset, "limit": call.limit, "listing_ids": [str(i) for i in call.listing_ids]}
        if isinstance(call, SearchHomes):
            return {"offset": call.offset, "request": search_request_for_preferences(self.state, infer_legacy_evidence=False).model_dump(mode="json")}
        if isinstance(call, LookupPlace):
            return {"query": place_search_name(call.query), "search_queries": list(call.search_queries)}
        if isinstance(call, CheckCommute):
            return {"listing_id": str(call.listing_id), "destination": call.destination}
        return {"listing_id": str(call.listing_id)}

    def adoption(self, call):
        if not call.recover_source_message_id:
            return self.recovered_input
        if call.reset_search or self.context_reset or (self.patch.operations and self.recovered_input is None):
            raise ValueError("RECOVERY.CURRENT_UPDATE_PRECEDES_INPUT")
        from api.platform.continuation import validate_adoption
        return validate_adoption(self.pending_input,source_id=call.recover_source_message_id,
            confirmation=call.recovery_confirmation_quote,message=self.message,
            revision=self.original.revision,values=self.original.model_dump(mode="json")["values"],now=datetime.now(UTC))

    def evidence(self, adopted=None):
        adopted = adopted or self.recovered_input
        if adopted is None:
            return {}, {}
        from zoneinfo import ZoneInfo
        return ({adopted.source_message_id:adopted.message},
                {adopted.source_message_id:adopted.reported_at.astimezone(ZoneInfo("Asia/Singapore")).date()})

    def proposed_patch(self, call):
        if call.resume_search_quote is not None:
            from api.domain.rental_followthrough import valid_resume_quote
            if not valid_resume_quote(call.resume_search_quote, self.message):
                raise ValueError("RESUME_CONTROL_QUOTE_NOT_GROUNDED")
        adopted = self.adoption(call)
        recovering = adopted if call.recover_source_message_id else None
        current = call.patch(self.original.revision,
            recovering.source_message_id if recovering else self.message_id,
            recovering.message if recovering else self.message)
        if recovering and not (current.operations or current.acknowledgements):
            raise ValueError("RECOVERY.EMPTY_REQUIREMENT_DELTA: re-interpret pending_input.message and submit its actual typed values; recovery flags alone do not restore anything")
        if len({op.field for op in current.operations}) != len(current.operations):
            raise ValueError("DUPLICATE_FIELD_PROPOSAL")
        prior = {v.field: v for v in self.state.values}
        from api.domain.cooking_need import cooking_evidence_changes
        # A repeated identical value is a no-op, not new current-turn evidence.
        # Do not reattribute its provenance or reject an otherwise valid delta
        # merely because the model echoed an already confirmed fact.
        current = current.model_copy(update={"operations": tuple(op for op in current.operations
            if not (op.op == "set" and op.field in prior
                    and not call.reset_search
                    and op.value == prior[op.field].value
                    and not cooking_evidence_changes(op, prior[op.field])
                    and op.strength == prior[op.field].strength
                    and (op.importance is None or op.importance == prior[op.field].importance)))})
        # Entity provenance is literal, not geocoded inference. Query tools may
        # expand a name; writing a new residence/destination must preserve the
        # user's actual entity span. Never turn a school's administrative area
        # returned by a lookup into an authorized residence constraint.
        named_fields = {PreferenceField.LOCATION_AREA, PreferenceField.DESTINATION_SCHOOL,
                        PreferenceField.DESTINATION_WORKPLACE, PreferenceField.DESTINATION_FREQUENT}
        for op in current.operations:
            if (op.op == "set" and op.field in named_fields and isinstance(op.value, str)
                    and not re.search(entity_pattern(op.value.strip()), op.evidence_text or "", re.IGNORECASE)
                    and not grounded_destination_refinement(op, prior, reset=call.reset_search)):
                raise ValueError("ENTITY_VALUE_REQUIRES_USER_LITERAL")
        if call.reset_search:
            quote = call.reset_quote or self.message
            if not quote.strip() or quote not in self.message or len(quote) > 500:
                raise ValueError("RESET_QUOTE_NOT_GROUNDED")
            fields = {v.field for state in (self.original, self.state)
                      for v in (*state.values, *state.pending_clarifications,
                                *state.consultation.acknowledgements)}
            operations = {f: PreferenceOperation(op="remove", field=f,
                source_message_id=self.message_id, evidence_text=quote) for f in fields}
        else:
            operations = {op.field: op for op in self.patch.operations}
        operations.update({op.field: op for op in current.operations})
        acknowledgements = {} if call.reset_search else {a.field: a for a in self.patch.acknowledgements}
        acknowledgements.update({a.field: a for a in current.acknowledgements})
        patch = PreferencePatch(base_revision=self.original.revision,
                                operations=tuple(operations.values()),
                                acknowledgements=tuple(acknowledgements.values()))
        return patch, call.profile or (RentalProfile.GENERAL if call.reset_search else self.profile)

    def current_renter_actor_binding(self, *, reset_search=False):
        """Rebuild ephemeral proof from the actual owned task's user reports.

        Never accept an actor context from a model action or concatenate past
        reports into the current evidence string. Legacy paths remain strict.
        """
        if self.task_protocol != 'rental-task-context-v2':
            return {}
        state = self.task_state
        if (state is None or state.owner_id != str(self.user_id)
                or state.task_id != str(self.task_id)
                or state.message_id != self.message_id
                or state.epoch != self.context_epoch_start_turn):
            raise ValueError('RENTER_CONTEXT_OWNED_BINDING_REQUIRED')
        from api.domain.renter_actor import bind_renter_actor_context
        owned = {key: getattr(state, key)
            for key in ('owner_id', 'task_id', 'epoch', 'message_id')}
        reports = (self.message,) if reset_search or self.context_reset else self.user_reports
        actor = bind_renter_actor_context(reports=reports,
            current_message=self.message, owned_context=owned)
        return {'actor_context': actor, 'owned_context': owned}

    def prepare_preference_change(self, call):
        """Validate through the sole writer reducer without mutating task state."""
        patch, profile = self.proposed_patch(call)
        adopted = self.adoption(call)
        evidence_messages, reference_dates = self.evidence(adopted)
        actor_binding = self.current_renter_actor_binding(reset_search=call.reset_search)
        reset_scope = self.reset_scope_for(patch, call) if call.reset_search else self.reset_reduction_scope
        reset_reduction = self.reset_reduction_for(patch, scope=reset_scope)
        if call.profile is not None:
            from api.domain.preferences import grounded_rental_profile
            profile_report = adopted.message if call.recover_source_message_id else self.message
            profile_actor = None if call.recover_source_message_id else actor_binding.get('actor_context')
            if not grounded_rental_profile(call.profile, profile_report, actor_context=profile_actor):
                raise ValueError('PROFILE_REQUIRES_CURRENT_LITERAL')
        transition = apply_preference_patch(self.original, patch,
            client_message_id=self.message_id, user_message=self.message,
            proposed_profile=profile, strict_proposal=True,
            evidence_messages=evidence_messages,reference_dates=reference_dates,
            reset_reduction=reset_reduction, **actor_binding)
        fields = {v.field for v in transition.state.values}
        if PreferenceField.RENTAL_PRIVACY in fields and PreferenceField.RENTAL_MODE not in fields:
            raise ValueError("PRIVACY_REQUIRES_EXPLICIT_RENTAL_MODE")
        values = {v.field: v.value for v in transition.state.values}
        if values.get(PreferenceField.RENTAL_MODE) == "whole_unit" and PreferenceField.RENTAL_PRIVACY in fields:
            raise ValueError("ROOM_PRIVACY_FIELD_DOES_NOT_APPLY_TO_WHOLE_UNIT")
        notes = dict(self.notes)
        if call.reset_search:
            notes = {k: n.model_copy(update={"status": "withdrawn"}) for k, n in notes.items()}
        note_message = adopted.message if call.recover_source_message_id else self.message
        note_source = adopted.source_message_id if call.recover_source_message_id else self.message_id
        for quote in call.note_quotes(note_message):
            if any(n.quote == quote and n.status == "unverified" for n in notes.values()):
                continue
            if not quote.strip() or len(quote) > 500 or quote not in note_message:
                raise ValueError("NOTE_QUOTE_NOT_GROUNDED")
            key = hashlib.sha256((note_source + quote).encode()).hexdigest()[:24]
            notes[key] = ContextNote(id=key, source_message_id=note_source, quote=quote)
        if call.withdraw_notes:
            if not call.withdrawal_quote or call.withdrawal_quote not in self.message:
                raise ValueError("WITHDRAWAL_NOT_GROUNDED")
            for key in call.withdraw_notes:
                if key not in notes:
                    raise ValueError("NOTE_NOT_FOUND")
                notes[key] = notes[key].model_copy(update={"status": "withdrawn"})
        if len(notes) > 30:
            # Prune only withdrawn read-view entries; original turn/audit
            # records remain immutable. Active user concerns are not lost.
            for key in list(notes):
                if len(notes) <= 30:
                    break
                if notes[key].status == "withdrawn":
                    del notes[key]
            if len(notes) > 30:
                raise ValueError("CONTEXT_NOTE_LIMIT")
        return patch, profile, adopted, transition, notes

    def reset_scope_for(self, patch, call):
        from api.domain.reset_reduction import make_server_reset_scope
        return make_server_reset_scope(self, patch, call.reset_quote or self.message)

    def reset_reduction_for(self, patch, *, scope=None):
        scope = scope if scope is not None else self.reset_reduction_scope
        if scope is None:
            return None
        from api.domain.reset_reduction import (
            bind_server_reset,
            validate_server_reset_scope,
        )
        descriptors = validate_server_reset_scope(scope, self)
        return bind_server_reset(prior=self.original, patch=patch, message=self.message,
            source_id=self.message_id, quote=scope['quote'], fields={operation.field for operation in descriptors})

    def validated_requirement_resolution(self, resolution):
        """Preflight independent dependency groups against the same writer.

        This is not another preference authority: each cumulative accepted
        action is checked with prepare_preference_change, and actual execution
        repeats that validation before the sole final transaction. Rejected
        targets remain declared, never silently accepted or counted as saved.
        """
        from dataclasses import replace

        from api.domain.rental_need_changes import merge_need_change_groups

        accepted, groups = [], []
        issues = list(resolution.issues)
        rejected = list(resolution.rejected_targets)
        for group in resolution.groups:
            if group.action is None or group.issues:
                groups.append(group)
                continue
            candidate = merge_need_change_groups((*accepted, group))
            try:
                self.prepare_preference_change(candidate)
            except ValueError as exc:
                issue = {"path": "changes." + group.key,
                    "reason": str(exc).split(":", 1)[0]}
                groups.append(replace(group, action=None, issues=(issue,)))
                issues.append(issue)
                rejected.extend(group.targets)
            else:
                accepted.append(group)
                groups.append(group)
        return replace(resolution, accepted_action=merge_need_change_groups(tuple(accepted)),
            groups=tuple(groups), rejected_targets=tuple(dict.fromkeys(rejected)), issues=tuple(issues))

    def execute(self, call, *, session=None, provider=None, explicit_selection=False, background_routes=True):
        if isinstance(call, (CheckCommute, CompareCommutes, PlanJourney)):
            from api.domain.rental_route_work import route_work_policy
            if not route_work_policy(self).work_allowed:
                raise ValueError('ROUTE.WORK_DEFERRED')
        if isinstance(call, (SearchHomes, CheckCommute, CompareCommutes)):
            from api.domain.cooking_need import validate_cooking_transition
            validate_cooking_transition(self.original, self.state, self.message)
        if isinstance(call, UpdatePreferences):
            patch, profile, adopted, transition, notes = self.prepare_preference_change(call)
            if {n.quote for n in self.notes.values() if n.status == "unverified"} != {n.quote for n in notes.values() if n.status == "unverified"}:
                # New user clarifications can change who an offer suits even
                # when no canonical field exists yet (for example occupant sex).
                # Old work remains auditable, but must not hide newly useful IDs.
                self.comparison_history = ()
            reset_scope = self.reset_scope_for(patch, call) if call.reset_search else self.reset_reduction_scope
            self.patch, self.profile, self.state, self.notes = patch, profile, transition.state, notes
            self.recovered_input = adopted
            if call.reset_search:
                self.context_reset = True
                self.reset_reduction_scope = reset_scope
                self.pending_input = None
                self.recovered_input = None
                self.journey = None
                self.user_reports = (self.message,)
                self.route_refs.clear()
                # Historical source records stay auditable, but a reset cannot
                # authorize reusing a route from the preceding search epoch.
                for observation in self.observations.values():
                    if observation.get("verified_route"):
                        observation["verified_route"] = False
                self.search_request = self.search_result = self.search_identity = None
                self.observed_listing_ids.clear()
                self.historical_listing_ids.clear()
                self.discovery_history = ()
            from api.domain.rental_followthrough import valid_response_request_quote
            response_requested = not self.task_protocol and valid_response_request_quote(call.response_request_quote, self.message)
            response_purpose = {
                "status": "accepted" if response_requested else (
                    "rejected" if call.response_request_quote is not None else "not_requested"),
                "quote": call.response_request_quote,
                "code": ("RESPONSE_REQUEST_QUOTE_NOT_GROUNDED"
                    if call.response_request_quote is not None and not response_requested else None),
                "instruction": ("This auxiliary response purpose was not established. The independently validated "
                    "requirements above are staged; do not claim this quote requested an answer or granted housing work."
                    if call.response_request_quote is not None and not response_requested else None),
            }
            if self.task_protocol:
                purpose = self.task_state.purpose if self.task_state else None
                response_goal = next((goal for goal in purpose.goals if goal.kind != 'needs'), None) if purpose else None
                response_purpose = {'status': 'accepted' if response_goal else 'not_requested',
                    'quote': response_goal.quote if response_goal else None, 'code': None,
                    'origin': 'accepted_typed_task_context', 'permission_granted': False}
            return {"status": "staged_not_committed", "preferences": model_state_view(self.state),
                    "response_request": response_purpose,
                    "context_reset": call.reset_search,
                    "notes": [n.model_dump(mode="json") for n in notes.values()
                              if n.status == "unverified"]}
        if isinstance(call, PlanJourney):
            if self.user_id is None or self.task_id is None:
                raise ValueError("ROUTE.OWNED_CONTEXT_REQUIRED")
            from api.services.journeys import plan_journey
            journey = self.journey_input(call)
            result = plan_journey(session, user_id=self.user_id, task_id=self.task_id,
                preference_revision=self.original.revision, journey=journey,
                address_provider=provider)
            self.journey = journey
            return {**result, "preference_identity": state_identity(self.state)}
        if isinstance(call, CompareCommutes):
            refreshed = None
            if self.search_result is None or self.search_identity != state_identity(self.state) or self.search_is_partial:
                refreshed = self.execute(SearchHomes(tool="listings.search"), session=session,
                    provider=provider, background_routes=False)
            locality = getattr(self, 'search_locality', None)
            if (hasattr(self, 'search_locality') and self.search_request.destination_anchors
                    and (locality is None or not locality.reference_address)):
                return {"status": "failed", "code": "ROUTE.DESTINATION_REFERENCE_UNRESOLVED",
                    "destination": self.search_request.destination_anchors[0],
                    "route_observations": [],
                    "instruction": "Resolve this shared destination once using places.lookup with the original query and grounded full-name search_queries before retrying candidate routes. No per-listing route was attempted. Do not infer no suitable homes."}
            from api.commute.providers import OneMapRouteProvider
            from api.config import settings
            from api.services.commute_comparison import (
                MemoProvider,
                compare_candidates,
                refinement_start_window,
            )
            from api.services.route_budget import BudgetedRouteProvider
            if self.comparison_providers is None:
                from api.services.provider_cache import CachedAddressProvider
                base_addresses = provider or OneMapAddressProvider(token=settings.ONEMAP_SEARCH_TOKEN or settings.ONEMAP_ROUTE_TOKEN, timeout_seconds=0.8)
                if isinstance(base_addresses,OneMapAddressProvider):
                    base_addresses = CachedAddressProvider(base_addresses,bind=session.get_bind(),user_id=self.user_id)
                self.comparison_providers = (MemoProvider(base_addresses, "resolve"),
                    MemoProvider(BudgetedRouteProvider(
                        OneMapRouteProvider(settings.ONEMAP_ROUTE_TOKEN, timeout_seconds=3),
                        bind=session.get_bind(), user_id=self.user_id, task_id=self.task_id, cache_enabled=True), "calculate"))
            addresses, routes = self.comparison_providers
            from api.services.conversation_commutes import check_candidate_commute
            pool = {str(r.listing_id): {"observation_id": str(r.observation_id)} for r in self.search_result.listings}
            reference_steps = {}
            def check(row):
                self.observed_listing_ids.add(row.listing_id)
                result = check_candidate_commute(session, user_id=self.user_id, task_id=self.task_id,
                    preference_revision=self.original.revision, listing_id=row.listing_id,
                    address_provider=addresses, route_provider=routes, validated_state=self.state,
                    qualified_pool=pool, catalog_fence=self.search_result.projection.catalog_revision if self.search_result.projection else None,
                    deferred_reference_steps=reference_steps)
                return {**result, "listing": self.decision_card(row), "preference_identity": state_identity(self.state)}
            candidates = self.search_result.listings
            if call.listing_ids:
                by_id = {r.listing_id: r for r in candidates}
                if not set(call.listing_ids).issubset(self.observed_listing_ids):
                    raise ValueError("ROUTE.SELECTION_NOT_SHOWN_TO_MODEL")
                if not set(call.listing_ids).issubset(by_id):
                    raise ValueError("ROUTE.SELECTION_NOT_CURRENT_SEARCH")
                candidates = tuple(by_id[i] for i in call.listing_ids)
            decisions = {str(r.listing_id): self.decision(r) for r in candidates}
            from api.services.rental_progressive_gate import measurement_allowed
            blocked = {key: value for key, value in decisions.items()
                       if not measurement_allowed(next(r for r in candidates if str(r.listing_id) == key), self)}
            # Explicit single-item inspection remains available via commute.check.
            # Batch exploration never spends provider budget on known conflicts.
            candidates = tuple(r for r in candidates if str(r.listing_id) not in blocked)
            self.route_admission.update(blocked)
            def refine(row):
                steps = reference_steps.get(row.listing_id)
                if steps is None:
                    return None
                try:
                    refined = next(steps)
                except StopIteration:
                    return None
                return {**refined, "listing": self.decision_card(row), "preference_identity": state_identity(self.state)}
            from time import monotonic

            from api.services.comparison_deadline import (
                ComparisonDeadline,
                comparison_scope,
            )
            expires = self.comparison_deadline
            if expires is None:
                expires = monotonic() + min(15, self.comparison_seconds_budget)
            deadline = ComparisonDeadline(expires, control=self.comparison_control)
            try:
                with comparison_scope(deadline):
                    result = compare_candidates(candidates, check, offset=call.offset, limit=call.limit,
                        seconds=min(self.comparison_seconds_budget, deadline.remaining()), refine=refine,
                        minimum_refinement_work_seconds=refinement_start_window(addresses, routes),
                        goal=next((v.value for v in self.state.values if v.field == PreferenceField.COMMUTE_MAX_MINUTES), None))
            finally:
                for steps in reference_steps.values():
                    steps.close()
            result["excluded_before_measurement"] = [v.model_dump(mode="json") for v in blocked.values()]
            from api.services.rental_progressive_gate import current_plan
            progression = current_plan(self)
            result["rental_progressive_plan"] = progression.model_dump(mode="json") if progression else None
            for child in result["route_observations"]:
                # Failures are attempts in THIS owned state too. Without this
                # identity the selection closer mistakes a provider failure for
                # an unchecked candidate and repeats it in the same request.
                child["preference_identity"] = state_identity(self.state)
            result["listings"] = [r["listing"] for r in result["route_observations"]]
            result["selection_scope"] = "explicit_observed_ids" if call.listing_ids else "ranked_pool_batch"
            result["selected_ids"] = [str(i) for i in call.listing_ids]
            result["catalog_revision"] = self.search_result.projection.catalog_revision if self.search_result.projection else None
            result["preference_identity"] = state_identity(self.state)
            from api.commute.capabilities import route_capabilities
            result["route_capabilities"] = route_capabilities(self.state, admitted=self.allow_commute)
            if refreshed is not None:
                result["refreshed_search"] = {k: refreshed[k] for k in
                    ("executed_criteria", "total", "locality_coverage", "comparison_candidates")}
            return result
        if isinstance(call, CheckCommute):
            if self.user_id is None or self.task_id is None:
                raise ValueError("ROUTE.OWNED_CONTEXT_REQUIRED")
            detail = self.execute(ReadHome(tool="listings.detail",listing_id=call.listing_id),session=session,provider=provider)
            from api.domain.rental_decision import explicit_conflict_inspection
            admission = detail["listing"].get("rental_decision", {})
            inspection = explicit_conflict_inspection(self.message)
            selected_row = next(r for r in self.search_result.listings if r.listing_id == call.listing_id)
            from api.services.rental_progressive_gate import measurement_allowed
            if not measurement_allowed(selected_row, self) and not inspection:
                return {"status": "succeeded", "reason": "RENTAL.KNOWN_CONFLICT_BEFORE_MEASUREMENT",
                    "preference_identity": state_identity(self.state), "listing": detail["listing"],
                    "excluded_before_measurement": [admission], "provider_attempted": False,
                    "instruction": "Clarify material advertised eligibility before automatic routes. Unknown user eligibility is not a match; source facts cannot be supplied by user preference. Explicit inspection of a conflicting option does not make the home suitable."}
            from api.services.conversation_commutes import check_candidate_commute
            result = check_candidate_commute(session,user_id=self.user_id,task_id=self.task_id,
                preference_revision=self.original.revision,listing_id=call.listing_id,
                destination_text=call.destination,address_provider=provider,
                validated_state=self.state,
                qualified_pool={str(call.listing_id):{"observation_id":detail["listing"]["observation_id"]}},
                catalog_fence=self.search_result.projection.catalog_revision if self.search_result.projection else None)
            if result.get("verified_route"):
                self.route_refs[str(call.listing_id)] = result["route"]["cache_id"]
                from api.commute.advisor_evaluation import apply_route_evidence
                from api.services.conversation_route_evidence import bound_route_records
                rows = bound_route_records(session,user_id=self.user_id,task_id=self.task_id,
                    state=self.state,refs=self.route_refs,pending_base_revision=self.original.revision)
                self.search_result = apply_route_evidence(self.state,self.search_result,rows,estimated=True)
            return {**result,"preference_identity":state_identity(self.state),
                    "inspection_only": inspection,
                    "listing":{"listing_id":str(call.listing_id),
                               "observation_id":detail["listing"]["observation_id"]}}
        if isinstance(call, SearchHomes):
            if (call.offset and self.search_result is not None
                    and not self.search_is_partial
                    and self.search_identity == state_identity(self.state)
                    and self.search_offer_default == (not explicit_selection and private_room_default(self.state))):
                from api.services.search import _projection_metadata
                if self.search_result.projection and _projection_metadata(session).catalog_revision == self.search_result.projection.catalog_revision:
                    return self.search_page(call, background_routes=background_routes)
            request = search_request_for_preferences(self.state, infer_legacy_evidence=False)
            from api.services.rental_progressive_gate import is_source_task
            source_only = is_source_task(self)
            assessment_context = self.assessment_context()
            if source_only:
                # An explicitly factual advertisement browse is not matching
                # against accepted personal conditions. The same source-only
                # role is used by exact owned reads, cards and final validation.
                request = ListingSearchRequest(advisor_policy=request.advisor_policy,
                    locations=request.locations, soft_locations=request.soft_locations)
                assessment_context = assessment_context.model_copy(update={'scope': 'source_browse'})
            rejected = self.state.consultation.listing_feedback.rejected_listing_ids
            place_provider = provider or address_provider()
            if isinstance(place_provider, OneMapAddressProvider):
                # Bounded lookups share the caller's registered search deadline;
                # the local per-request cap never expands that allowance.
                place_provider = OneMapAddressProvider(token=place_provider.token,
                    timeout_seconds=min(place_provider.timeout_seconds, 1.2))
            locality = resolve_owned_locality(session, request, user_id=self.user_id,
                task_id=self.task_id, preference_revision=self.original.revision,
                provider=place_provider)
            offer_default = not source_only and not explicit_selection and private_room_default(self.state)
            locality_diagnostics = {}
            # Compile the entire authorized pool once before adviser reranking;
            # do not re-evaluate the corpus for each public-sized result page.
            result = search_listings(session, request, excluded_listing_ids=rejected,
                locality=locality, locality_diagnostics=locality_diagnostics,
                default_private_rooms=offer_default, _all_candidates=True, assessment_context=assessment_context)
            candidates = list(result.listings)
            cursor = result.next_cursor
            page_count = 1
            while cursor:
                page = search_listings(session, request.model_copy(update={"cursor": cursor}),
                    excluded_listing_ids=rejected, locality=locality,
                    default_private_rooms=offer_default, assessment_context=assessment_context)
                candidates.extend(page.listings)
                cursor = page.next_cursor
                page_count += 1
            result = result.model_copy(update={"listings": tuple(candidates), "next_cursor": None})
            if not source_only:
                from api.services.comparison_deadline import work_checkpoint
                result = rank_search_result(self.state, result, check_work=work_checkpoint)
            self.search_request, self.search_result = request, result
            self.search_is_partial = False
            self.search_identity = state_identity(self.state)
            if self.route_refs and not source_only:
                from api.commute.advisor_evaluation import apply_route_evidence
                from api.services.conversation_route_evidence import bound_route_records
                rows = bound_route_records(session, user_id=self.user_id,
                    task_id=self.task_id, state=self.state, refs=self.route_refs,
                    pending_base_revision=self.original.revision)
                self.search_result = result = apply_route_evidence(self.state, result, rows, estimated=True)
            locality_diagnostics["retrieved_pages"] = page_count
            self.search_diagnostics = locality_diagnostics
            self.search_locality = locality
            self.search_offer_default = offer_default
            return self.search_page(call, background_routes=background_routes)
        if isinstance(call, ReadHome):
            refresh = None
            if self.search_result is None or self.search_identity != state_identity(self.state):
                if call.listing_id not in self.historical_listing_ids:
                    raise ValueError("SEARCH_CURRENT_PREFERENCES_FIRST")
                # Source inspection must not geocode/rerank the whole inventory.
                # Revalidate the bounded owned references against the SAME live
                # publication and requirement gates; this is not a discovery pool.
                request = search_request_for_preferences(self.state, infer_legacy_evidence=False)
                from api.services.rental_owned_comparison import comparison_ids
                from api.services.rental_progressive_gate import is_source_task
                source_only = is_source_task(self)
                assessment_context = self.assessment_context()
                if source_only:
                    # Exact owned source reads retain current publication gates,
                    # not the personal search/ranking predicate. Observing an
                    # excluded ad does not make it a personally eligible home.
                    request = ListingSearchRequest(advisor_policy=request.advisor_policy)
                    assessment_context = assessment_context.model_copy(update={'scope': 'source_browse'})
                requested_sources = comparison_ids(self)
                result = search_listings(session, request,
                    excluded_listing_ids=self.state.consultation.listing_feedback.rejected_listing_ids,
                    only_listing_ids=requested_sources or tuple(self.historical_listing_ids), assessment_context=assessment_context)
                self.search_request, self.search_result = request, result if source_only else rank_search_result(self.state, result)
                self.search_identity = state_identity(self.state)
                self.search_is_partial = True
                self.search_locality = None
                refresh = {'scope': 'owned_historical_subset_not_inventory',
                    'executed_criteria': request.model_dump(mode='json'),
                    'total': result.total, 'inspected_rows': len(result.listings),
                    'instruction': 'Current source revalidation only, not a complete search or inventory absence proof. Explicit new search/commute comparison requires full retrieval.'}
            row = next((r for r in self.search_result.listings if r.listing_id == call.listing_id), None)
            if row is None:
                raise ValueError("LISTING_OUTSIDE_CURRENT_SEARCH")
            self.observed_listing_ids.add(row.listing_id)
            from api.services.enrichment import (
                EnrichmentNotFoundError,
                EnrichmentService,
            )
            try:
                nearby = EnrichmentService(session).listing_payload(row.listing_id)
                # Exact property evidence, not admin correction fields or raw instructions.
                nearby = {"amenities": nearby["amenities"], "geo_usable": bool(
                    nearby["geo_fact"] and nearby["geo_fact"]["usable"])}
            except EnrichmentNotFoundError:
                nearby = {"amenities": None, "geo_usable": False}
            return {"status": "succeeded", "listing": self.decision_card(row, detail=True),
                    "catalog_revision": self.search_result.projection.catalog_revision if self.search_result.projection else None,
                    "search_revalidation": refresh,
                    "nearby_evidence": nearby,
                    "limitation": "Amenity distances are straight-line, not travel times. Missing/stale coverage is unknown, not zero."}
        if isinstance(call, LookupPlace):
            from api.services.dynamic_places import (
                DestinationPlaceLookup,
                DynamicPlaceLookup,
                OwnedPlaceLookup,
                record_place,
            )
            from api.services.location_references import StationReferenceLookup
            actual_provider = provider or address_provider()
            if isinstance(actual_provider, OneMapAddressProvider):
                actual_provider = OneMapAddressProvider(token=actual_provider.token, timeout_seconds=1.5)
                from api.services.provider_cache import CachedAddressProvider
                actual_provider = CachedAddressProvider(actual_provider, bind=session.get_bind(), user_id=self.user_id)
            from api.services.rental_completion import destination_lookup_applies
            from api.services.rental_task_lifecycle import owned_factual_place
            factual_place = self.task_protocol == 'rental-task-context-v2' and owned_factual_place(self, call)
            destination_reference = (self.task_protocol == 'rental-task-context-v2'
                and not factual_place
                and destination_lookup_applies(self.state, call.query))
            from api.services.rental_destination_address import (
                CurrentDestinationAddressLookup,
                address_reference_disclosure,
                current_destination_address,
            )
            binding = current_destination_address(self, call.query) if destination_reference else None
            reference_binding = None
            if binding is not None:
                tracker = DestinationPlaceLookup(actual_provider)
                owned = OwnedPlaceLookup(session, user_id=self.user_id, task_id=self.task_id, provider=tracker)
                lookup = CurrentDestinationAddressLookup(owned, binding, call.search_queries, tracker=tracker)
                resolution = lookup.resolve(call.query)
                source_expiry = owned.reference_expires_at
                if lookup.identity_scope is not None:
                    from datetime import timedelta
                    from types import SimpleNamespace

                    from api.services.commutes import CommuteService
                    destination = CommuteService(session).resolve_destination(user_id=self.user_id,
                        task_id=self.task_id, kind='custom', raw_text=call.query,
                        preference_revision=self.original.revision,
                        provider=SimpleNamespace(resolve=lambda query: resolution))
                    destination.expires_at = min(destination.expires_at,
                        source_expiry or datetime.now(UTC)+timedelta(days=1))
                    source_expiry = destination.expires_at
                    reference_binding = {**binding.payload(), 'provider_identity_scope': lookup.identity_scope,
                        'verified_address': resolution.standardized_address,
                        'reference_expires_at': source_expiry.isoformat()}
            else:
                lookup = (DestinationPlaceLookup if destination_reference else DynamicPlaceLookup)(
                    actual_provider, call.search_queries)
                owned = OwnedPlaceLookup(session, user_id=self.user_id, task_id=self.task_id, provider=lookup)
                resolution = owned.resolve(call.query)
                source_expiry = owned.reference_expires_at
            saved = record_place(session, user_id=self.user_id, task_id=self.task_id,
                revision=self.original.revision, raw=call.query, resolution=resolution,
                source_expires_at=source_expiry)
            # A prior search without the resolved endpoint must not remain the
            # discovery authority after lookup succeeds in the same turn.
            if saved is not None or reference_binding is not None:
                from api.services.dynamic_places import compatible_expansion
                for value in self.state.values:
                    if (not factual_place and value.field in {PreferenceField.DESTINATION_SCHOOL,
                            PreferenceField.DESTINATION_WORKPLACE, PreferenceField.DESTINATION_FREQUENT}
                            and value.value != call.query
                            and compatible_expansion(str(value.value), call.query)):
                        record_place(session, user_id=self.user_id, task_id=self.task_id,
                            revision=self.original.revision, raw=str(value.value),
                            resolution=resolution.model_copy(update={"query_text": str(value.value)}),
                            source_expires_at=source_expiry)
                # Each registered tool uses its own session. Persist only the
                # owned observational reference before closing this session;
                # staged requirements remain in-memory until final validation.
                session.commit()
                self.search_identity = None
            from api.services.location_references import (
                destination_reference_disclosure,
            )
            from api.services.rental_destination_address import (
                owned_address_reference_disclosure,
            )
            assumption = (address_reference_disclosure(binding, lookup.identity_scope) if reference_binding
                else owned_address_reference_disclosure(session, user_id=self.user_id, task_id=self.task_id,
                    query=call.query, address=resolution.standardized_address)
                    if destination_reference and self.task_state is not None and session is not None and StationReferenceLookup._trusted(resolution)
                    else None) or (destination_reference_disclosure(call.query) if destination_reference else None)
            return {"status": "succeeded", "query": call.query, "provider": "OneMap",
                    "observed_at": datetime.now(UTC).isoformat(),
                    "resolution": resolution.model_dump(mode="json"),
                    "resolution_status": "resolved_reference" if StationReferenceLookup._trusted(resolution) else "unresolved",
                    "attempted_queries": lookup.attempts,
                    "rejected_search_queries": getattr(lookup, "rejected_alternatives", []),
                    "shared_task_reference": saved,
                    **({'reference_binding': reference_binding} if reference_binding else {}),
                    **({'reference_assumption': assumption}
                        if assumption and StationReferenceLookup._trusted(resolution) else {}),
                    "limitation": "Provider-verified public reference point, not a property coordinate or a user-confirmed entrance. Name the selected building/address; unknown remains unresolved. If search preceded this resolution, search again before selecting commute candidates."}
        raise ValueError("UNKNOWN_TOOL")

    @user_choice_projection_scope()
    def search_page(self, call, *, background_routes=True):
        request, result = self.search_request, self.search_result
        locality_diagnostics = dict(self.search_diagnostics)
        locality, offer_default = self.search_locality, self.search_offer_default
        offset = call.offset
        from api.domain.candidate_discovery import discovery_identity
        same_scope_history = tuple(history for history in self.discovery_history
            if history.preference_identity == discovery_identity(self.state)
            and result.projection and history.catalog_revision == result.projection.catalog_revision)
        read_before = {key for history in same_scope_history for key in history.detailed_listing_ids}
        # Continuation advances source reads even when a soft reranking is not
        # a request to discard the old baseline. Unlike explicit-more, it does
        # not restrict the current eligibility plan to fresh IDs.
        if self.comparison_continuation and not self.discovery_advance and not self.context_reset and not offset:
            # A refinement answer changes eligibility, even when all source
            # rows were read before. Re-expose current rows once the unread
            # frontier is exhausted; historical reading is not current proof.
            # Explicit "other options" below still requires fresh IDs.
            offset = next((i for i, row in enumerate(result.listings)
                if row.listing_id not in read_before), 0)
        prior = set()
        self.fresh_discovery_ids = None
        if self.discovery_advance and not self.context_reset and same_scope_history:
            # A request for new options must advance actual source detail reads,
            # not just compact hints while recycling the same twelve ads. This
            # coverage is hard-query/catalog fenced; it never certifies fit or
            # removes old baselines from the internal current comparison pool.
            prior = read_before | set(self.baseline_listing_ids)
            self.fresh_discovery_ids = tuple(
                row.listing_id for row in result.listings if row.listing_id not in prior)
            if not offset and prior:
                offset = next((i for i, row in enumerate(result.listings) if row.listing_id not in prior), len(result.listings))
        if offset > len(result.listings):
            raise ValueError("SEARCH.DISCOVERY_OFFSET_OUT_OF_RANGE")
        from api.domain.candidate_discovery import discovery_index
        discovery = discovery_index(result.listings, offset=offset)
        self.observed_listing_ids.update(UUID(r["listing_id"]) for r in discovery["candidate_index"])
        remaining = [(i, row) for i, row in enumerate(result.listings[offset:], offset)
                     if row.listing_id not in prior]
        selected_page = remaining[:12]
        page = [row for _, row in selected_page]
        page_end = selected_page[-1][0] + 1 if selected_page else len(result.listings)
        self.observed_listing_ids.update(r.listing_id for r in page)
        from api.services.candidate_pool import shortlist_rows
        if prior:
            from copy import copy
            fresh_view = copy(self)
            fresh_view.search_result = result.model_copy(update={
                "listings": tuple(row for row in result.listings if row.listing_id not in prior)})
            fresh_view.baseline_listing_ids = ()
            shortlist = shortlist_rows(fresh_view)
        else:
            shortlist = shortlist_rows(self)
        if self.response_goal is not None and not self.context_reset:
            # A genuine new-options request may coexist with an explanation of
            # the retained choice. Expose its current source in an existing
            # shortlist slot; do not borrow the prior qualification or route.
            from api.services.rental_progressive_gate import personalized_allowed
            retained = [row for row in result.listings if row.listing_id in self.baseline_listing_ids
                and personalized_allowed(row, self)][:1]
            shortlist = retained + [row for row in shortlist if row not in retained]
            shortlist = shortlist[:4]
        self.observed_listing_ids.update(r.listing_id for r in shortlist)
        locality_diagnostics["retrieved_unique_candidates"] = len({r.listing_id for r in result.listings})
        automatic = {}
        # Choose useful compatible observed leads BEFORE paying for routes.
        # The model submits their IDs explicitly; ranked-pool batches remain
        # available for exploration, never mistaken for the final selection.
        from api.domain.rental_route_work import route_work_policy
        if (self.allow_commute and route_work_policy(self).work_allowed and background_routes
                and result.listings and request.destination_anchors):
            automatic = {"commute_next_offset": 0,
                "commute_instruction": "Select useful compatible observed listing IDs, then call commute.compare with listing_ids before displaying them. Search has NOT queried routes. Other inventory is not unsuitable merely because it remains unmeasured."}
        from api.commute.capabilities import route_capabilities
        from api.services.rental_progressive_gate import current_plan
        progression = current_plan(self)
        return {**discovery, **automatic, "status": "succeeded", "executed_criteria": request.model_dump(mode="json"),
                "rental_progressive_plan": progression.model_dump(mode="json") if progression else None,
                "catalog_revision": result.projection.catalog_revision if result.projection else None,
                "route_capabilities": route_capabilities(self.state, admitted=self.allow_commute),
                "retrieval_reference": locality.disclosure() if locality else None,
                "destination_resolution": {"queries": list(request.destination_anchors),
                    "status": "resolved_reference" if locality and locality.reference_address else "not_resolved",
                    "instruction": "If unresolved, call places.lookup with the ORIGINAL destination query and up to2 full-name search_queries, then search again. Do not repeat candidate route attempts against the same unresolved endpoint."} if request.destination_anchors else None,
                "locality_coverage": locality_diagnostics,
                "offer_assumption": ("尚未明确房型，先比较独享房间及待核实房间线索，不将搭房/床位报价当作独享房间；这是可修改的比较默认值，不是已确认需求。" if offer_default else None),
                "total": result.total, "eligible": result.eligible_total,
                "unknown_dimensions": result.unavailable_dimensions,
                "failure_summary": [s.model_dump(mode="json") for s in result.hard_failure_summary],
                "listings": [self.decision_card(r) for r in page],
                "exploration_candidates": [self.decision_card(r) for r in shortlist],
                "comparison_baseline_ids": [str(r.listing_id) for r in shortlist
                    if r.listing_id in self.baseline_listing_ids],
                "comparison_baseline_instruction": "Previously selected leads were re-read against current needs, not confirmed matches. Compare useful baselines with upgrades, retaining unknowns. New higher prices alone prove no upgrade. Routes must be measured/revalidated this turn; do not copy historical minutes. Explicit new-options requests need not repeat old leads.",
                "exploration_scope": "Full current ranked pool shortlist, not all inventory measured or all restrictions confirmed.",
                "inspected_rows": len(page),
                "model_page_offset": offset,
                "previously_read_candidates": len(read_before),
                "next_offset": page_end if page_end < len(result.listings) else None,
                "comparison_candidates": len(result.listings),
                "limitation": "Search scope is bounded. Destinations alone do not prove proximity or commute; source reports are not independently verified."}

    def assessment_context(self):
        from api.domain.rental_decision import CandidateAssessmentContext
        return CandidateAssessmentContext(state=self.state, reports=self.user_reports,
            context_quotes=tuple(n.quote for n in self.notes.values() if n.status != 'withdrawn'),
            eligibility_answers=getattr(self, 'eligibility_answers', ()),
            catalog_revision=getattr(getattr(self.search_result, 'projection', None), 'catalog_revision', None),
            owner_id=str(self.user_id) if self.user_id is not None else None,
            task_id=str(self.task_id) if self.task_id is not None else None,
            context_epoch=str(self.context_epoch_start_turn))

    def decision(self, row):
        from api.services.comparison_deadline import work_checkpoint
        work_checkpoint()
        from api.domain.rental_decision import decision_evidence
        quotes = tuple(n.quote for n in self.notes.values() if n.status != "withdrawn")
        answers = getattr(self, "eligibility_answers", ())
        key = (id(row), state_identity(self.state), quotes, self.user_reports,
            tuple(answer.model_dump_json() for answer in answers), str(self.user_id),
            str(self.task_id), str(self.context_epoch_start_turn),
            getattr(getattr(self.search_result, 'projection', None), 'catalog_revision', None))
        if not hasattr(self, "_decision_cache"):
            self._decision_cache = {}
        if key not in self._decision_cache:
            self._decision_cache[key] = decision_evidence(row, self.state,
                reports=self.user_reports, context_quotes=quotes,
                eligibility_answers=answers,
                catalog_revision=getattr(getattr(self.search_result, 'projection', None), 'catalog_revision', None),
                owner_id=str(self.user_id) if self.user_id is not None else None,
                task_id=str(self.task_id) if self.task_id is not None else None,
                context_epoch=str(self.context_epoch_start_turn))
        from api.services.rental_progressive_gate import apply_current_route_limit
        return apply_current_route_limit(self._decision_cache[key], row, self)

    def paused_source_read_allowed(self, call):
        if self.task_protocol:
            purpose = self.task_state.purpose if self.task_state else None
            from api.services.rental_active_goals import active_goals
            allowed = {key for goal in active_goals(self) if goal.kind in {'source_inspection', 'owned_comparison'}
                for key in goal.listing_ids} if purpose else set()
            return isinstance(call, ReadHome) and str(call.listing_id) in allowed and call.listing_id in self.historical_listing_ids
        from api.domain.rental_followthrough import source_consultation_requested
        from api.services.rental_owned_comparison import comparison_ids
        if not isinstance(call, ReadHome) or call.listing_id not in self.historical_listing_ids:
            return False
        if source_consultation_requested(self.message):
            from api.services.rental_source_consultation import consultation_ids
            return call.listing_id in consultation_ids(self)
        return call.listing_id in comparison_ids(self)

    def decision_card(self, row, detail=False):
        decision = self.decision(row)
        return {**self.card(row, detail=detail),
            "claim_assessment": assess_listing_claims(row, decision).model_dump(mode="json"),
            "rental_decision": decision.model_dump(mode="json")}

    @staticmethod
    def card(row, detail=False):
        fields = {"listing_id", "title", "address", "monthly_rent_sgd", "bedrooms",
                  "max_occupants", "rental_mode", "landlord_resident", "utilities_included", "cooking_allowed",
                  "private_bathroom", "eligibility", "missing_fields", "hard_failure_reasons",
                  "advisor_group", "source_url", "observation_id",
                  "fact_observed_at", "two_occupants_allowed", "two_occupant_rent_sgd",
                  "availability_date", "availability_text"}
        if detail:
            fields |= {"description", "field_statuses"}
        value = row.model_dump(mode="json", include=fields)
        from api.domain.room_quality import room_quality
        value["room_quality"] = room_quality(row).model_dump(mode="json")
        value["locality_evidence"] = [reason.model_dump(mode="json") for reason in row.match_reasons
            if reason.code in {"DESTINATION_COARSE_HINT", "DESTINATION_PRECISE_NEARBY"}]
        value["claim_assessment"] = assess_listing_claims(row).model_dump(mode="json")
        value["evidence_authority"] = {
            "listing_fields": "normalized_advertisement_reports_not_owner_confirmation",
            "source_excerpt": "advertisement_claims_not_independently_verified",
            "live_availability": "not_checked",
        }
        if row.advisor_evidence:
            value["source_scope"] = row.advisor_evidence.source_scope.model_dump(mode="json")
            value["offer_price_basis"] = {"privacy": row.advisor_evidence.privacy,
                "monthly_status": row.advisor_evidence.monthly_status,
                "multiple_addresses": row.advisor_evidence.multiple_addresses,
                "privacy_conflict": row.advisor_evidence.privacy_conflict,
                "source_offers": [o.model_dump(mode="json") for o in row.advisor_evidence.advertised_offers],
                "instruction": "Use source_offers (rental_decision.offers in compact views) party/period evidence, not bare numbers. rental_decision.advertised_fields separately retains source-recorded normalized amounts: these may be quoted as recorded prices with their unresolved party/period or negotiable-source conflict, never as confirmed monthly totals. Do not claim the record contains no price when it contains such an amount. document_monthly_context is a contextual advertised monthly interpretation, not an explicitly linked price-period or current owner confirmation. Describe an offer as within the monthly budget only when that exact room and party have a comparable monthly total within the accepted cap. If party, room, billing period or price association is unresolved, explicitly say budget fit is unknown; never call a mixed group within budget just because raw numbers are below the cap. Other unqualified numbers are not comparable party totals. Source ads do not verify vacancy."}
        if not detail and row.description:
            # Bounded source text helps the adviser detect contradictory prices
            # or room scope without another model round-trip. Still an untrusted
            # source report, never a silently corrected canonical property fact.
            value["source_excerpt"] = row.description[:1200]
        if row.advisor_evaluation:
            value["criterion_evidence"] = {c.criterion.value: c.result
                for c in row.advisor_evaluation.criteria}
        if detail and value.get("description"):
            value["description"] = value["description"][:2000]
        return value


def address_provider():
    from api.config import settings
    return OneMapAddressProvider(token=settings.ONEMAP_SEARCH_TOKEN or settings.ONEMAP_ROUTE_TOKEN,
                                 timeout_seconds=3.0)
