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
from api.domain.requirement_semantics import entity_pattern
from api.domain.room_offer import private_room_default
from api.enrichment.providers import OneMapAddressProvider
from api.services.rental_search import search_request_for_preferences
from api.services.search import search_listings
from api.services.search_locality import resolve_owned_locality


def model_state_view(state):
    """Compact semantic read view; original provenance remains in PostgreSQL."""
    from api.domain.cooking_need import effective_cooking_minimum
    return {"revision": state.revision, "profile": state.profile.value,
        "effective_cooking_minimum": effective_cooking_minimum(state),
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

    def __init__(self, context, *, message, message_id, user_id=None, task_id=None, allow_commute=False):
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
        self.route_refs = {}
        self.sources = {}
        self.source_listing_ids = {}
        self.observed_listing_ids = set()
        self.observations = {}
        self.context_reset = False
        self.comparison_providers = None
        self.comparison_seconds_budget = 25.0
        self.comparison_history = context.comparison_history
        self.discovery_history = context.discovery_history
        self.route_admission = {}
        self.exploration_stop_reason = None
        self.exploration_extended = False
        from api.domain.rental_followthrough import explicit_more_options
        self.discovery_advance = explicit_more_options(message)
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
        if call.response_request_quote is not None and (not call.response_request_quote.strip()
                or call.response_request_quote not in self.message):
            raise ValueError('RESPONSE_REQUEST_QUOTE_NOT_GROUNDED')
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

    def execute(self, call, *, session=None, provider=None, explicit_selection=False, background_routes=True):
        if isinstance(call, (SearchHomes, CheckCommute, CompareCommutes)):
            from api.domain.cooking_need import validate_cooking_transition
            validate_cooking_transition(self.original, self.state, self.message)
        if isinstance(call, UpdatePreferences):
            patch, profile = self.proposed_patch(call)
            adopted = self.adoption(call)
            evidence_messages, reference_dates = self.evidence(adopted)
            transition = apply_preference_patch(self.original, patch,
                client_message_id=self.message_id, user_message=self.message,
                proposed_profile=profile, strict_proposal=True,
                evidence_messages=evidence_messages,reference_dates=reference_dates)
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
            if {n.quote for n in self.notes.values() if n.status == "unverified"} != {n.quote for n in notes.values() if n.status == "unverified"}:
                # New user clarifications can change who an offer suits even
                # when no canonical field exists yet (for example occupant sex).
                # Old work remains auditable, but must not hide newly useful IDs.
                self.comparison_history = ()
            self.patch, self.profile, self.state, self.notes = patch, profile, transition.state, notes
            self.recovered_input = adopted
            if call.reset_search:
                self.context_reset = True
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
            return {"status": "staged_not_committed", "preferences": model_state_view(self.state),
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
            from api.services.commute_comparison import MemoProvider, compare_candidates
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
            def check(row):
                self.observed_listing_ids.add(row.listing_id)
                result = check_candidate_commute(session, user_id=self.user_id, task_id=self.task_id,
                    preference_revision=self.original.revision, listing_id=row.listing_id,
                    address_provider=addresses, route_provider=routes, validated_state=self.state,
                    qualified_pool=pool, catalog_fence=self.search_result.projection.catalog_revision if self.search_result.projection else None)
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
            blocked = {key: value for key, value in decisions.items()
                       if value.automatic_route == "excluded_known_conflict"}
            # Explicit single-item inspection remains available via commute.check.
            # Batch exploration never spends provider budget on known conflicts.
            candidates = tuple(r for r in candidates if str(r.listing_id) not in blocked)
            self.route_admission.update(blocked)
            result = compare_candidates(candidates, check, offset=call.offset, limit=call.limit,
                seconds=self.comparison_seconds_budget,
                goal=next((v.value for v in self.state.values if v.field == PreferenceField.COMMUTE_MAX_MINUTES), None))
            result["excluded_before_measurement"] = [v.model_dump(mode="json") for v in blocked.values()]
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
            if admission.get("automatic_route") == "excluded_known_conflict" and not inspection:
                return {"status": "succeeded", "reason": "RENTAL.KNOWN_CONFLICT_BEFORE_MEASUREMENT",
                    "preference_identity": state_identity(self.state), "listing": detail["listing"],
                    "excluded_before_measurement": [admission], "provider_attempted": False,
                    "instruction": "Explain the evidenced incompatibility. An explicit user request to inspect a conflicting option may still calculate a reference route; it does not make the home suitable."}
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
            rejected = self.state.consultation.listing_feedback.rejected_listing_ids
            place_provider = provider or address_provider()
            if isinstance(place_provider, OneMapAddressProvider):
                # At most three bounded lookups must fit the existing 5s search-tool budget.
                place_provider = OneMapAddressProvider(token=place_provider.token,
                    timeout_seconds=min(place_provider.timeout_seconds, 1.2))
            locality = resolve_owned_locality(session, request, user_id=self.user_id,
                task_id=self.task_id, preference_revision=self.original.revision,
                provider=place_provider)
            offer_default = not explicit_selection and private_room_default(self.state)
            locality_diagnostics = {}
            # Exhaust current published search pages before adviser reranking.
            # Catalog-bound cursor rejects concurrent source changes, not partial success.
            result = search_listings(session, request, excluded_listing_ids=rejected,
                locality=locality, locality_diagnostics=locality_diagnostics,
                default_private_rooms=offer_default)
            candidates = list(result.listings)
            cursor = result.next_cursor
            page_count = 1
            while cursor:
                page = search_listings(session, request.model_copy(update={"cursor": cursor}),
                    excluded_listing_ids=rejected, locality=locality,
                    default_private_rooms=offer_default)
                candidates.extend(page.listings)
                cursor = page.next_cursor
                page_count += 1
            result = rank_search_result(self.state, result.model_copy(update={
                "listings": tuple(candidates), "next_cursor": None}))
            self.search_request, self.search_result = request, result
            self.search_is_partial = False
            self.search_identity = state_identity(self.state)
            if self.route_refs:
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
                result = search_listings(session, request,
                    excluded_listing_ids=self.state.consultation.listing_feedback.rejected_listing_ids,
                    only_listing_ids=tuple(self.historical_listing_ids))
                self.search_request, self.search_result = request, rank_search_result(self.state, result)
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
            lookup = DynamicPlaceLookup(actual_provider, call.search_queries)
            owned = OwnedPlaceLookup(session, user_id=self.user_id, task_id=self.task_id, provider=lookup)
            resolution = owned.resolve(call.query)
            saved = record_place(session, user_id=self.user_id, task_id=self.task_id,
                revision=self.original.revision, raw=call.query, resolution=resolution)
            # A prior search without the resolved endpoint must not remain the
            # discovery authority after lookup succeeds in the same turn.
            if saved is not None:
                from api.services.dynamic_places import compatible_expansion
                for value in self.state.values:
                    if (value.field in {PreferenceField.DESTINATION_SCHOOL,
                            PreferenceField.DESTINATION_WORKPLACE, PreferenceField.DESTINATION_FREQUENT}
                            and value.value != call.query
                            and compatible_expansion(str(value.value), call.query)):
                        record_place(session, user_id=self.user_id, task_id=self.task_id,
                            revision=self.original.revision, raw=str(value.value),
                            resolution=resolution.model_copy(update={"query_text": str(value.value)}))
                # Each registered tool uses its own session. Persist only the
                # owned observational reference before closing this session;
                # staged requirements remain in-memory until final validation.
                session.commit()
                self.search_identity = None
            return {"status": "succeeded", "query": call.query, "provider": "OneMap",
                    "observed_at": datetime.now(UTC).isoformat(),
                    "resolution": resolution.model_dump(mode="json"),
                    "resolution_status": "resolved_reference" if StationReferenceLookup._trusted(resolution) else "unresolved",
                    "attempted_queries": lookup.attempts,
                    "rejected_search_queries": getattr(lookup, "rejected_alternatives", []),
                    "shared_task_reference": saved,
                    "limitation": "Provider-verified public reference point, not a property coordinate or a user-confirmed entrance. Name the selected building/address; unknown remains unresolved. If search preceded this resolution, search again before selecting commute candidates."}
        raise ValueError("UNKNOWN_TOOL")

    def search_page(self, call, *, background_routes=True):
        request, result = self.search_request, self.search_result
        locality_diagnostics = dict(self.search_diagnostics)
        locality, offer_default = self.search_locality, self.search_offer_default
        offset = call.offset
        from api.domain.candidate_discovery import discovery_identity
        read_before = {key for history in self.discovery_history
            if history.preference_identity == discovery_identity(self.state)
            and result.projection and history.catalog_revision == result.projection.catalog_revision
            for key in history.detailed_listing_ids}
        prior = set()
        if not offset and self.discovery_advance and result.projection:
            # Model exposure is not user exposure. Do not discard every nearby
            # alternative merely because a previous tool page contained it.
            prior = set(self.baseline_listing_ids)
            if prior:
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
        shortlist = shortlist_rows(self)
        self.observed_listing_ids.update(r.listing_id for r in shortlist)
        locality_diagnostics["retrieved_unique_candidates"] = len({r.listing_id for r in result.listings})
        automatic = {}
        # Choose useful compatible observed leads BEFORE paying for routes.
        # The model submits their IDs explicitly; ranked-pool batches remain
        # available for exploration, never mistaken for the final selection.
        if self.allow_commute and background_routes and result.listings and request.destination_anchors:
            automatic = {"commute_next_offset": 0,
                "commute_instruction": "Select useful compatible observed listing IDs, then call commute.compare with listing_ids before displaying them. Search has NOT queried routes. Other inventory is not unsuitable merely because it remains unmeasured."}
        from api.commute.capabilities import route_capabilities
        return {**discovery, **automatic, "status": "succeeded", "executed_criteria": request.model_dump(mode="json"),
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

    def decision(self, row):
        from api.domain.rental_decision import decision_evidence
        return decision_evidence(row, self.state, reports=self.user_reports,
            context_quotes=tuple(n.quote for n in self.notes.values() if n.status != "withdrawn"))

    def paused_source_read_allowed(self, call):
        from api.domain.rental_followthrough import source_consultation_requested
        return (isinstance(call, ReadHome) and call.listing_id in self.historical_listing_ids
                and source_consultation_requested(self.message))

    def decision_card(self, row, detail=False):
        return {**self.card(row, detail=detail), "rental_decision": self.decision(row).model_dump(mode="json")}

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
