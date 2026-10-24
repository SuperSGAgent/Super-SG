from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session
from test_advisor_routes_postgres import FixtureProvider, case, engine
from test_conversation_agent_tools import tools
from test_rental_constraint_fidelity import preference

from api.domain.conversation_agent import AgentStep, CheckCommute
from api.domain.preferences import PreferenceState
from api.persistence.models import UserTask
from api.services.commutes import CommuteNotFoundError, PreferenceRevisionStaleError
from api.services.conversation_agent import validate_answer
from api.services.conversation_commutes import check_candidate_commute
from api.services.conversation_tools import ConversationTools, state_identity

__all__ = ["case", "engine"]


def set_anchor(case):
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        state.values += (preference("destination.workplace", "Public UAT destination"),)
        task.preference_state = state.model_dump(mode="json")


def check(case, **kw):
    with Session(case.engine) as s:
        return check_candidate_commute(
            s,
            user_id=case.owner,
            task_id=case.task_id,
            preference_revision=1,
            listing_id=case.ids[0],
            address_provider=SimpleNamespace(),
            **kw,
        )


def test_real_pg_route_observation_preserves_preference_and_discloses_reference_scenario(
    case,
):
    set_anchor(case)
    provider = FixtureProvider()
    with Session(case.engine) as s:
        before = dict(s.get(UserTask, case.task_id).preference_state)
    result = check(case, route_provider=provider)
    assert result["verified_route"] and result["route"]["total_minutes"] == 40
    assert result["provider_calls"] == 1 and provider.calls == 1
    assert result["binding"]["preference_revision"] == 1
    assert "08:30" in result["assumptions"] and "不是实时保证" in result["assumptions"]
    with Session(case.engine) as s:
        assert s.get(UserTask, case.task_id).preference_state == before


def test_real_pg_owner_and_revision_fences_are_not_relaxed(case):
    set_anchor(case)
    with Session(case.engine) as s, pytest.raises(CommuteNotFoundError):
        check_candidate_commute(
            s,
            user_id="another-owner",
            task_id=case.task_id,
            preference_revision=1,
            listing_id=case.ids[0],
            address_provider=None,
        )
    with Session(case.engine) as s, s.begin():
        s.get(UserTask, case.task_id).preference_revision = 2
    with pytest.raises(PreferenceRevisionStaleError):
        check(case, route_provider=FixtureProvider())


def test_real_pg_inflight_revision_change_rejects_route_result(case):
    set_anchor(case)

    def change():
        with Session(case.engine) as other, other.begin():
            other.get(UserTask, case.task_id).preference_revision = 2

    with pytest.raises(PreferenceRevisionStaleError):
        check(case, route_provider=FixtureProvider(change))


def test_validated_staged_destination_is_queried_without_writing_preferences(
    case, monkeypatch
):
    import api.services.conversation_commutes as module
    from api.domain.conversation_agent import ConversationContext, SearchHomes
    from api.domain.rental_need_changes import RentalNeedChanges

    provider = FixtureProvider()
    monkeypatch.setattr(module, "OneMapRouteProvider", lambda *a, **k: provider)
    with Session(case.engine) as s:
        task = s.get(UserTask, case.task_id)
        before = dict(task.preference_state)
        t = ConversationTools(
            ConversationContext(
                preferences=PreferenceState.model_validate(task.preference_state)
            ),
            message="去Public UAT destination，预算改成1700",
            message_id="staged-route",
            user_id=case.owner,
            task_id=case.task_id,
        )
        t.execute(
            RentalNeedChanges(
                workplace="Public UAT destination", budget_ceiling_sgd=1700
            ).to_action(t.message)
        )
        t.execute(SearchHomes(tool="listings.search"), session=s)
        key = next(iter(t.observed_listing_ids))
        result = t.execute(
            CheckCommute(tool="commute.check", listing_id=key), session=s
        )
        assert (
            result["verified_route"]
            and result["binding"]["destination_text"] == "Public UAT destination"
        )
        assert s.get(UserTask, case.task_id).preference_state == before
        assert t.state.revision == 2 and t.original.revision == 1
        assert provider.calls == 1


def observed():
    t = tools()
    t.sources["source-1"] = {"tool": "commute.check"}
    t.observations["source-1"] = {
        "verified_route": True,
        "route": {"total_minutes": 49.2, "expires_at": "2099-01-01T00:00:00+00:00"},
        "preference_identity": state_identity(t.state),
    }
    return t


def answer(text="参考通勤约49分钟", minutes=49):
    return AgentStep(
        action="answer",
        reply=text,
        citations=["source-1"],
        travel_references=[
            {
                "kind": "verified_measurement",
                "text": text,
                "minutes": minutes,
                "source": "source-1",
            }
        ],
    )


def test_only_exact_observed_measurement_or_rounded_minute_is_accepted():
    validate_answer(answer(), observed())
    with pytest.raises(ValueError, match="DURATION_MISMATCH"):
        validate_answer(answer(text="参考通勤约30分钟", minutes=30), observed())


def test_one_route_does_not_authorize_unattributed_other_route_numbers():
    a = answer().model_copy(update={"reply": "参考通勤约49分钟，另一个地方步行10分钟"})
    with pytest.raises(ValueError, match="UNSUPPORTED_TRAVEL_MEASUREMENT"):
        validate_answer(a, observed())


def test_route_source_must_be_cited_and_staged_context_unchanged():
    t = observed()
    with pytest.raises(ValueError, match="SOURCE_NOT_CITED"):
        validate_answer(answer().model_copy(update={"citations": ()}), t)
    t.state = PreferenceState(values=(preference("budget.max_monthly_sgd", 1000),))
    with pytest.raises(ValueError, match="CONTEXT_CHANGED"):
        validate_answer(answer(), t)


def test_real_pg_noop_turn_observation_binding_keeps_strict_route_api_fence(case):
    from api.services.commutes import CommuteService
    from api.services.conversation_route_evidence import bound_route_records

    set_anchor(case)
    result = check(case, route_provider=FixtureProvider())
    refs = {str(case.ids[0]): result["route"]["cache_id"]}
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        state.revision = 2
        task.preference_revision = 2
        task.preference_state = state.model_dump(mode="json")
    with Session(case.engine) as s:
        state = PreferenceState.model_validate(
            s.get(UserTask, case.task_id).preference_state
        )
        assert case.ids[0] in bound_route_records(
            s, user_id=case.owner, task_id=case.task_id, state=state, refs=refs
        )
        # The original route API is NOT relaxed or rebased to a different revision.
        assert (
            CommuteService(s).list_routes(user_id=case.owner, task_id=case.task_id)
            == []
        )
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        state.values = tuple(
            v.model_copy(update={"value": 1700})
            if v.field.value == "budget.max_monthly_sgd"
            else v
            for v in state.values
        )
        task.preference_state = state.model_dump(mode="json")
    with Session(case.engine) as s:
        state = PreferenceState.model_validate(
            s.get(UserTask, case.task_id).preference_state
        )
        assert not bound_route_records(
            s, user_id=case.owner, task_id=case.task_id, state=state, refs=refs
        )


def test_real_pg_changed_geo_or_foreign_cache_cannot_be_rebound(case):
    from api.persistence.models import CommuteRouteCache, PropertyGeoFact
    from api.services.conversation_route_evidence import bound_route_records

    set_anchor(case)
    result = check(case, route_provider=FixtureProvider())
    refs = {str(case.ids[0]): result["route"]["cache_id"]}
    with Session(case.engine) as s, s.begin():
        cache = s.get(CommuteRouteCache, result["route"]["cache_id"])
        s.get(PropertyGeoFact, cache.origin_geo_fact_id).is_current = False
    with Session(case.engine) as s:
        state = PreferenceState.model_validate(
            s.get(UserTask, case.task_id).preference_state
        )
        assert not bound_route_records(
            s, user_id=case.owner, task_id=case.task_id, state=state, refs=refs
        )


def test_saved_explicit_unsupported_modes_are_not_changed_to_transit(case):
    from api.domain.rental_need_changes import RentalNeedChanges

    set_anchor(case)
    change = RentalNeedChanges(commute_mode="drive", commute_time_semantics="arrive_by")
    staged = change.to_action("我只开车，要求按到达时间计算")
    assert {o.f.value: o.v for o in staged.operations} == {
        "commute.mode": "drive",
        "commute.time_semantics": "arrive_by",
    }
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        state.values += (
            preference("commute.mode", "drive"),
            preference("commute.time_semantics", "arrive_by"),
        )
        task.preference_state = state.model_dump(mode="json")
    provider = FixtureProvider()
    result = check(case, route_provider=provider)
    assert result["status"] == "unsupported" and provider.calls == 0


def test_two_campuses_remain_an_explicit_endpoint_choice(case):
    from api.persistence.models import CommuteDestination

    set_anchor(case)
    with Session(case.engine) as s, s.begin():
        dest = s.get(CommuteDestination, case.destination_id)
        dest.ambiguous = True
        dest.latitude = None
        dest.longitude = None
        dest.candidates = [
            {"address": "campus A", "latitude": 1.31, "longitude": 103.81},
            {"address": "campus B", "latitude": 1.32, "longitude": 103.82},
        ]
    provider = FixtureProvider()
    result = check(case, route_provider=provider)
    assert (
        result["status"] == "needs_confirmation"
        and len(result["destination"]["candidates"]) == 2
    )
    assert provider.calls == 0


def test_release_without_route_admission_does_not_advertise_route_schemas():
    from api.domain.rental_need_changes import (
        ConversationWireStep,
        LegacyConversationWireStep,
    )
    from api.services.conversation_transport import native_tool_specs

    assert "commute.check" not in str(LegacyConversationWireStep.model_json_schema())
    assert "commute.check" in str(ConversationWireStep.model_json_schema())
    assert "check_commute" not in str(native_tool_specs())
    assert "check_commute" in str(native_tool_specs(allow_commute=True))


def test_real_pg_snapshot_source_binding_and_over_target_not_satisfied(case):
    from uuid import UUID, uuid4

    from api.commute.advisor_evaluation import apply_route_evidence
    from api.domain.advisor_ranking import rank_search_result
    from api.domain.rental_advisor import AdvisorDecision
    from api.persistence.models import CommuteRouteCache, PropertyGeoFact
    from api.services.conversation_route_evidence import POLICY
    from api.services.recommendations import RecommendationService
    from api.services.rental_search import search_request_for_preferences
    from api.services.search import search_listings
    from api.services.workflows import RentalWorkflowService

    set_anchor(case)
    result = check(case, route_provider=FixtureProvider())
    key = case.ids[0]
    cache_id = UUID(result["route"]["cache_id"])
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        state.revision = 2
        task.preference_revision = 2
        task.preference_state = state.model_dump(mode="json")
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        run = (
            RentalWorkflowService(s)
            .start(
                user_id=case.owner,
                task_id=case.task_id,
                client_message_id="route-snapshot-" + uuid4().hex,
                request_hash=uuid4().hex,
                expected_preference_revision=2,
                release_id=None,
                max_tool_calls=4,
                time_budget_ms=30000,
                lease_owner="test-conversation-route",
                lease_seconds=45,
            )
            .run
        )
        request = search_request_for_preferences(state)
        found = rank_search_result(state, search_listings(s, request))
        found = apply_route_evidence(
            state, found, {key: s.get(CommuteRouteCache, cache_id)}, estimated=True
        )
        advisor = AdvisorDecision(
            policy_version="conversation-agent-v1",
            action="preview",
            candidate_ids=(str(key),),
            preference_revision=2,
            summary="参考路线40分钟，超过30分钟偏好。",
            model_status="model",
            reason_codes=("MODEL_LED_CONSULTATION",),
        )
        snap = RecommendationService(s).build_and_store(
            user_id=case.owner,
            task_id=case.task_id,
            workflow_run_id=run.id,
            state=state,
            search_request=request,
            search_result=found,
            advisor=advisor,
            observed_route_ids={str(key): str(cache_id)},
        )
        assert snap.binding.route_policy_version == POLICY
        assert snap.preview[0].route_evidence_id == cache_id
        assert not any(
            "40" in text or "在期望范围内" in text for text in snap.preview[0].satisfied
        )
        assert any("40" in text for text in snap.preview[0].unknowns)
    with Session(case.engine) as s:
        assert (
            RecommendationService(s)
            .current(user_id=case.owner, task_id=case.task_id)
            .binding.context_current
        )
    with Session(case.engine) as s, s.begin():
        cache = s.get(CommuteRouteCache, cache_id)
        s.get(PropertyGeoFact, cache.origin_geo_fact_id).is_current = False
    with Session(case.engine) as s:
        assert (
            not RecommendationService(s)
            .current(user_id=case.owner, task_id=case.task_id)
            .binding.context_current
        )


def test_expired_measurement_cannot_support_current_answer():
    t = observed()
    t.observations["source-1"]["route"]["expires_at"] = "2020-01-01T00:00:00+00:00"
    with pytest.raises(ValueError, match="ROUTE_OBSERVATION_EXPIRED"):
        validate_answer(answer(), t)


def test_missing_precise_origin_returns_gap_without_provider_call(case):
    from api.persistence.models import PropertyGeoFact
    from api.services.commutes import CommuteService

    set_anchor(case)
    with Session(case.engine) as s, s.begin():
        origin = CommuteService(s)._origin(case.ids[0])
        s.get(PropertyGeoFact, origin.id).is_current = False
    provider = FixtureProvider()
    result = check(case, route_provider=provider)
    assert result["status"] == "needs_origin" and "楼栋/邮编" in result["message"]
    assert provider.calls == 0 and "route" not in result


def test_unconfigured_provider_returns_no_minutes(case, monkeypatch):
    from api.config import settings

    set_anchor(case)
    monkeypatch.setattr(settings, "ROUTE_PROVIDER_ENABLED", False)
    result = check(case)
    assert result["status"] == "unavailable" and "route" not in result


def test_route_provider_failure_never_changes_saved_requirements(case):
    from api.commute.providers import RouteProviderError

    set_anchor(case)
    with Session(case.engine) as s:
        before = dict(s.get(UserTask, case.task_id).preference_state)

    class FailingProvider(FixtureProvider):
        def calculate(self, query):
            raise RouteProviderError("timeout")

    with pytest.raises(RouteProviderError):
        check(case, route_provider=FailingProvider())
    with Session(case.engine) as s:
        assert s.get(UserTask, case.task_id).preference_state == before


def test_reset_invalidates_request_local_route_authority():
    from api.domain.conversation_agent import UpdatePreferences

    t = tools("重新开始找房")
    t.observations["source-1"] = {"verified_route": True}
    t.route_refs = {"old-listing": "old-cache"}
    t.execute(UpdatePreferences(tool="preferences.propose", reset_search=True))
    assert not t.route_refs
    assert t.observations["source-1"]["verified_route"] is False


def test_compound_postal_lookup_returns_candidates_not_an_automatic_endpoint():
    from api.enrichment.domain import AddressCandidate, AddressResolution
    from api.services.conversation_commutes import DestinationLookup

    calls = []
    result = AddressResolution(
        query_text="049213",
        precision="postal",
        ambiguous=False,
        latitude=1.29,
        longitude=103.85,
        postal_code="049213",
        candidates=[
            AddressCandidate(
                address="1 FULLERTON ROAD",
                postal_code="049213",
                latitude=1.29,
                longitude=103.85,
            )
        ],
    )

    def resolve(query):
        calls.append(query)
        return result

    provider = DestinationLookup(SimpleNamespace(resolve=resolve))
    found = provider.resolve("1 Wrong Road，邮编049213")
    assert calls == ["049213"] and found.ambiguous and found.latitude is None
    assert found.query_text == "1 Wrong Road，邮编049213" and len(found.candidates) == 1
    assert provider.resolve("049213").precision == "postal"


def test_readonly_route_batch_does_not_block_chat_but_two_chats_still_exclude(case):
    from uuid import uuid4

    from test_advisor_routes_postgres import start

    from api.domain.workflows import WorkflowInProgressError
    from api.services.workflows import RentalWorkflowService

    start(case)

    def begin(service, client):
        return service.start(
            user_id=case.owner,
            task_id=case.task_id,
            client_message_id=client,
            request_hash=uuid4().hex,
            expected_preference_revision=1,
            release_id=None,
            max_tool_calls=4,
            time_budget_ms=30000,
            lease_owner="test-chat",
            lease_seconds=45,
            exclusive_task_turn=True,
        )

    with Session(case.engine) as s, s.begin():
        # Even a route-looking client key is still a chat unless a genuine,
        # owned read-only batch relation exists on the server.
        run = begin(RentalWorkflowService(s), "advisor-route:not-a-real-batch").run
        assert run.status == "running"
    with Session(case.engine) as s, pytest.raises(WorkflowInProgressError):
        begin(RentalWorkflowService(s), "second-chat")


def test_route_reference_exact_span_may_include_address_punctuation_and_bus_number():
    text='925座到工作地，参考通勤49分钟。'
    a=answer().model_copy(update={'reply':text,
        'travel_references':(answer().travel_references[0].model_copy(update={'text':text}),)})
    validate_answer(a,observed())
    partial=a.model_copy(update={'reply':'乘241巴士后'+text})
    with pytest.raises(ValueError, match="UNSUPPORTED_ITINERARY_CLAIM"):
        validate_answer(partial,observed())
    with pytest.raises(ValueError,match='NOT_EXACT_SPAN'):
        validate_answer(a.model_copy(update={'reply':'改写后的通勤约49分钟'}),observed())


def test_partial_reference_cannot_cover_another_duration_in_same_clause():
    a=answer().model_copy(update={'reply':'参考通勤约49分钟再步行10分钟'})
    with pytest.raises(ValueError,match='UNSUPPORTED_TRAVEL_MEASUREMENT'):
        validate_answer(a,observed())


@pytest.mark.parametrize("raw", [
    "1 Fullerton Road, Singapore 049213",
    "1 FULLERTON ROAD，邮编049213",
    "THE FULLERTON, postal code 049213",
])
def test_compound_postal_exact_address_auto_resolves_without_user_confirmation(raw):
    from api.enrichment.domain import AddressCandidate, AddressResolution
    from api.services.conversation_commutes import DestinationLookup

    result = AddressResolution(
        query_text="049213", precision="postal", ambiguous=False,
        latitude=1.29, longitude=103.85, postal_code="049213",
        provider_version="common-elastic-v2",
        candidates=[AddressCandidate(
            address="1 FULLERTON ROAD", block="1", road="FULLERTON ROAD",
            building="THE FULLERTON", postal_code="049213",
            latitude=1.29, longitude=103.85,
        )],
    )
    found = DestinationLookup(SimpleNamespace(resolve=lambda q: result)).resolve(raw)
    assert not found.ambiguous and found.precision == "postal"
    assert found.query_text == raw and found.latitude == 1.29


@pytest.mark.parametrize("raw", [
    "1 Wrong Road, Singapore 049213",
    "NUS 049213", "near 1 FULLERTON ROAD 049213",
    "1 Fullerton Road 049213 or 138632",
])
def test_compound_postal_does_not_discard_conflict_or_vague_context(raw):
    from api.enrichment.domain import AddressCandidate, AddressResolution
    from api.services.conversation_commutes import DestinationLookup

    result = AddressResolution(
        query_text="049213", precision="postal", ambiguous=False,
        latitude=1.29, longitude=103.85, postal_code="049213",
        provider_version="common-elastic-v2",
        candidates=[AddressCandidate(address="1 FULLERTON ROAD",
            postal_code="049213", latitude=1.29, longitude=103.85)],
    )
    queries = []
    def resolve(query):
        queries.append(query)
        return result
    found = DestinationLookup(SimpleNamespace(resolve=resolve)).resolve(raw)
    if "138632" in raw:
        assert queries == [raw]  # Multiple postcodes are not silently reduced.
    else:
        assert found.ambiguous and found.latitude is None


def test_background_route_investigation_does_not_require_a_time_goal(case):
    set_anchor(case)
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        state.values = tuple(v for v in state.values if v.field.value != "commute.max_minutes")
        task.preference_state = state.model_dump(mode="json")
        before = dict(task.preference_state)
    result = check(case, route_provider=FixtureProvider())
    assert result["verified_route"] and result["route"]["total_minutes"] == 40
    with Session(case.engine) as s:
        assert s.get(UserTask, case.task_id).preference_state == before


def test_cached_compound_ambiguity_can_be_resolved_without_a_selection_panel(case):
    from api.enrichment.domain import AddressCandidate, AddressResolution
    from api.persistence.models import CommuteDestination

    anchor = "1 Fullerton Road, Singapore 049213"
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        state.values += (preference("destination.workplace", anchor),)
        task.preference_state = state.model_dump(mode="json")
        before = dict(task.preference_state)
        dest = s.get(CommuteDestination, case.destination_id)
        dest.raw_text = anchor
        dest.ambiguous = True
        dest.latitude = dest.longitude = None
        dest.candidates = [{"address": "1 FULLERTON ROAD", "latitude": 1.29, "longitude": 103.85}]
    resolved = AddressResolution(
        query_text="049213", precision="postal", ambiguous=False,
        latitude=1.29, longitude=103.85, postal_code="049213",
        provider_version="common-elastic-v2",
        candidates=[AddressCandidate(address="1 FULLERTON ROAD", block="1",
            road="FULLERTON ROAD", postal_code="049213", latitude=1.29, longitude=103.85)],
    )
    with Session(case.engine) as s:
        result = check_candidate_commute(s, user_id=case.owner, task_id=case.task_id,
            preference_revision=1, listing_id=case.ids[0],
            address_provider=SimpleNamespace(resolve=lambda query: resolved),
            route_provider=FixtureProvider())
    assert result["verified_route"]
    with Session(case.engine) as s:
        assert s.get(UserTask, case.task_id).preference_state == before
        assert not s.get(CommuteDestination, case.destination_id).is_current
        current = next(d for d in s.query(CommuteDestination).all() if d.task_id == case.task_id and d.is_current)
        assert not current.ambiguous and not current.confirmed_by_user


def test_actual_pg_cache_retains_all_itineraries_and_reuses_comparison(case):
    from api.persistence.models import CommuteRouteCache
    set_anchor(case)
    class Multiple(FixtureProvider):
        def calculate(self, query):
            result = super().calculate(query)
            first = result.itineraries[0]
            return result.model_copy(update={"itineraries": tuple(
                first.model_copy(update={"total_seconds": n}) for n in (2400, 2700, 3000)
            )})
    provider = Multiple()
    result = check(case, route_provider=provider)
    assert result["route"]["comparison"]["median_minutes"] == 45
    assert result["route"]["total_minutes"] == 40
    with Session(case.engine) as session:
        cache = session.get(CommuteRouteCache, result["route"]["cache_id"])
        assert len(cache.evidence["itineraries"]) == 3
        assert cache.total_seconds == 2400
    again = check(case, route_provider=provider)
    assert again["route"]["comparison"]["median_minutes"] == 45 and provider.calls == 1


def test_existing_ambiguous_nus_observation_can_use_new_default(case):
    from api.enrichment.domain import AddressResolution
    from api.persistence.models import CommuteDestination
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        state.values += (preference("destination.school", "NUS"),)
        task.preference_state = state.model_dump(mode="json")
        old = s.get(CommuteDestination, case.destination_id)
        old.raw_text = "NUS"
        old.ambiguous = True
        old.confirmed_by_user = False
        old.latitude = old.longitude = None
        old.standardized_address = None
    seen = []
    def resolve(query):
        seen.append(query)
        return AddressResolution(query_text=query, standardized_address="21 LOWER KENT RIDGE ROAD UNIVERSITY HALL SINGAPORE 119077",
            postal_code="119077", latitude=1.29714, longitude=103.77754, precision="building",
            ambiguous=False, provider="onemap", provider_version="common-elastic-v2")
    with Session(case.engine) as s:
        result = check_candidate_commute(s, user_id=case.owner, task_id=case.task_id,
            preference_revision=1, listing_id=case.ids[0], address_provider=SimpleNamespace(resolve=resolve),
            route_provider=FixtureProvider())
        assert result["verified_route"] and seen == ["NATIONAL UNIVERSITY OF SINGAPORE (UNIVERSITY HALL)"]
        assert result["binding"]["destination_text"] == "NUS"
        assert result["destination_reference"]["assumed"]
        assert "University Hall" in result["destination_reference"]["disclosure"]
