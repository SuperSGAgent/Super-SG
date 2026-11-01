from types import SimpleNamespace

import pytest

from api.domain.conversation_agent import (
    AgentStep,
    ConversationContext,
    UpdatePreferences,
)
from api.domain.preferences import PreferenceState
from api.services.conversation_agent import validate_answer
from api.services.conversation_tools import ConversationTools


def tools(message="预算最多1500，水电包不包都可以，希望安静"):
    return ConversationTools(ConversationContext(preferences=PreferenceState()),
                             message=message, message_id="turn-1")


def test_model_proposal_is_staged_exactly_and_invalid_followup_is_atomic():
    t = tools()
    first = UpdatePreferences(tool="preferences.propose", operations=[
        {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"},
        {"f": "utilities_included.required", "v": False, "s": "soft", "q": "水电包不包都可以"},
    ], notes=["希望安静"])
    assert t.execute(first)["status"] == "staged_not_committed"
    prior = t.state.model_dump(mode="json")
    assert {v.field.value: v.value for v in t.state.values} == {
        "budget.max_monthly_sgd": 1500, "utilities_included.required": False}
    assert not t.original.values
    with pytest.raises(ValueError):
        t.execute(UpdatePreferences(tool="preferences.propose", notes=["允许养狗"]))
    assert t.state.model_dump(mode="json") == prior
    assert len(t.notes) == 1


def test_no_model_edit_no_recovery_edit_for_cross_school_question():
    t = tools("NUS是哪里")
    answer = AgentStep(action="answer", reply="NUS是新加坡国立大学。")
    validate_answer(answer, t)
    assert not t.patch.operations
    assert not t.state.values


def test_explicit_reset_keeps_repeated_new_value_but_withdraws_old_concerns():
    first = tools("预算最多1500，在SMU上学，希望安静")
    first.execute(UpdatePreferences(tool="preferences.propose", operations=[
        {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"},
        {"f": "destination.school", "v": "SMU", "s": "hard", "q": "在SMU上学"}],
        notes=["希望安静"]))
    context = ConversationContext(preferences=first.state, notes=tuple(first.notes.values()))
    current = ConversationTools(context, message="重新开始找房，预算最多1500", message_id="reset-2")
    current.execute(UpdatePreferences(tool="preferences.propose", reset_search=True,
        reset_quote="重新开始找房", operations=[
            {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"}]))
    values = {v.field.value: v for v in current.state.values}
    assert list(values) == ["budget.max_monthly_sgd"]
    assert values["budget.max_monthly_sgd"].source_message_id == "reset-2"
    assert all(n.status == "withdrawn" for n in current.notes.values())
    assert current.context_reset
    assert len(context.preferences.values) == 2


def test_invalid_reset_quote_cannot_remove_previous_state_or_notes():
    first = tools("预算最多1500，希望安静")
    first.execute(UpdatePreferences(tool="preferences.propose", operations=[
        {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"}],
        notes=["希望安静"]))
    current = ConversationTools(ConversationContext(preferences=first.state,
        notes=tuple(first.notes.values())), message="NUS是哪里", message_id="question-2")
    before = current.state.model_dump(mode="json")
    with pytest.raises(ValueError, match="RESET_QUOTE_NOT_GROUNDED"):
        current.execute(UpdatePreferences(tool="preferences.propose", reset_search=True,
            reset_quote="重新开始"))
    assert current.state.model_dump(mode="json") == before
    assert not current.context_reset
    assert all(n.status == "unverified" for n in current.notes.values())


def test_withdrawal_requires_current_quote_and_does_not_modify_preferences():
    t = tools("希望安静，现在取消安静的要求")
    t.execute(UpdatePreferences(tool="preferences.propose", notes=["希望安静"]))
    key = next(iter(t.notes))
    t.execute(UpdatePreferences(tool="preferences.propose", withdraw_notes=[key],
                               withdrawal_quote="取消安静的要求"))
    assert t.notes[key].status == "withdrawn"
    assert not t.state.values


def test_echoed_confirmed_facts_do_not_acquire_new_evidence_or_block_valid_delta():
    initial = tools("预算最多1500，希望安静")
    initial.execute(UpdatePreferences(tool="preferences.propose", operations=[
        {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"}],
        notes=["希望安静"]))
    context = ConversationContext(preferences=initial.state, notes=tuple(initial.notes.values()))
    current = ConversationTools(context, message="改成NUS附近，其他不变", message_id="turn-2")
    current.execute(UpdatePreferences(tool="preferences.propose", operations=[
        {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"},
        {"f": "destination.school", "v": "NUS", "s": "hard", "q": "改成NUS附近"}],
        notes=["希望安静"]))
    values = {v.field.value: v for v in current.state.values}
    assert values["budget.max_monthly_sgd"].source_message_id == "turn-1"
    assert values["destination.school"].source_message_id == "turn-2"
    assert len(current.patch.operations) == 1
    assert len(current.notes) == 1


@pytest.mark.parametrize("step,code", [
    ({"action": "answer", "reply": "已查到", "citations": ["invented"]}, "SOURCE_NOT_OBSERVED"),
    ({"action": "answer", "reply": "没有房源", "intent": "no_suitable_candidates"}, "NO_RESULTS_REQUIRES_CURRENT_EMPTY_SEARCH"),
    ({"action": "answer", "reply": "推荐", "intent": "recommend"}, "SELECT_OBSERVED_CANDIDATES"),
])
def test_unexecuted_sources_and_search_claims_are_rejected(step, code):
    with pytest.raises(ValueError, match=code):
        validate_answer(AgentStep.model_validate(step), tools())


def test_missing_data_cannot_be_selected_as_fully_qualified():
    from uuid import uuid4

    from api.services.conversation_tools import state_identity
    t = tools()
    key = uuid4()
    t.sources["source-1"] = {"tool": "listings.search"}
    t.observed_listing_ids = {key}
    t.source_listing_ids["source-1"] = {key}
    t.search_identity = state_identity(t.state)
    t.search_result = SimpleNamespace(listings=[SimpleNamespace(listing_id=key, observation_id=uuid4(),
        title="普通房", description="租金面议。", advisor_group="pending")])
    with pytest.raises(ValueError, match="NOT_FULLY_QUALIFIED"):
        validate_answer(AgentStep(action="answer", reply="完全符合", intent="recommend",
                                  listing_ids=[key], citations=["source-1"]), t)
    with pytest.raises(ValueError, match="RENTAL.INTAKE_REQUIRED"):
        validate_answer(AgentStep(action="answer", reply="仅供初看，资料待核实", intent="preview",
                                  listing_ids=[key], citations=["source-1"]), t)


@pytest.mark.parametrize("reply", ["兀兰到学校约45–60分钟", "The commute takes 30 minutes.", "车程大约半小时", "a half hour away"])
def test_plausible_unsourced_travel_measurements_cannot_be_committed(reply):
    with pytest.raises(ValueError, match="UNSUPPORTED_TRAVEL_MEASUREMENT"):
        validate_answer(AgentStep(action="answer", reply=reply), tools())


@pytest.mark.parametrize("reply", ["一天有24小时。", "Cook for 30 minutes.", "应先核对合同中的24小时通知条款。"])
def test_non_route_time_units_do_not_become_a_dialogue_router(reply):
    validate_answer(AgentStep(action="answer", reply=reply), tools())


@pytest.mark.parametrize('field,value,quote', [
    ('location.area', 'Downtown Core', '想找靠近学校的房间'),
    ('destination.school', 'Singapore Management University', '我在SMU上学'),
    ('destination.workplace', 'north', '在one-north上班'),
])
def test_named_entities_cannot_be_inferred_from_provider_or_expanded_without_user_span(field, value, quote):
    t = tools(quote)
    if value == 'north':
        # Existing full-name boundary validator, not literal-substring acceptance.
        with pytest.raises(ValueError):
            t.execute(UpdatePreferences(tool='preferences.propose', operations=[
                {'f': field, 'v': value, 's': 'hard', 'q': quote}]))
    else:
        with pytest.raises(ValueError, match='ENTITY_VALUE_REQUIRES_USER_LITERAL'):
            t.execute(UpdatePreferences(tool='preferences.propose', operations=[
                {'f': field, 'v': value, 's': 'hard', 'q': quote}]))
    assert not t.state.values


def test_grounded_time_goal_is_not_a_fabricated_measurement():
    t = tools('希望通勤30分钟以内')
    t.execute(UpdatePreferences(tool='preferences.propose', operations=[
        {'f': 'commute.max_minutes', 'v': 30, 's': 'soft', 'q': '希望通勤30分钟以内'}]))
    answer = AgentStep(action='answer', reply='会以30分钟通勤为目标，实际路线尚未核实。',
        travel_references=[{'text': '会以30分钟通勤为目标', 'kind': 'user_goal', 'minutes': 30}])
    validate_answer(answer, t)
    with pytest.raises(ValueError, match='TRAVEL_REFERENCE_NUMBER_MISMATCH'):
        validate_answer(answer.model_copy(update={'reply': '会以45分钟通勤为目标，实际路线尚未核实。',
            'travel_references': [answer.travel_references[0].model_copy(update={'text': '会以45分钟通勤为目标'})]}), t)
    with pytest.raises(ValueError, match='TRAVEL_GOAL_NOT_IN_ACCEPTED_STATE'):
        validate_answer(answer, tools())


def test_advice_can_reference_an_observed_candidate_without_invalidating_the_turn():
    from uuid import uuid4

    from api.services.conversation_tools import state_identity
    t = tools("先看看广告")
    key = uuid4()
    t.sources['source-1'] = {'tool': 'listings.search'}
    t.source_listing_ids['source-1'] = {key}
    t.observed_listing_ids = {key}
    t.search_identity = state_identity(t.state)
    t.search_result = SimpleNamespace(listings=[SimpleNamespace(listing_id=key, advisor_group='pending')])
    validate_answer(AgentStep(action='answer', intent='advise', reply='这套可初步比较，条件尚待核实。',
        listing_ids=[key], citations=['source-1']), t)


def test_backend_binds_real_listing_provenance_but_never_accepts_invented_sources():
    from uuid import uuid4

    from api.services.conversation_agent import bind_execution_evidence
    t = tools()
    key = uuid4()
    t.sources['source-2'] = {'tool': 'listings.search'}
    t.source_listing_ids['source-2'] = {key}
    answer = AgentStep(action='answer', reply='可以初看，许可仍未知。', intent='advise', listing_ids=[key])
    assert bind_execution_evidence(answer, t).citations == ('source-2',)
    with pytest.raises(ValueError, match='SOURCE_NOT_OBSERVED'):
        bind_execution_evidence(answer.model_copy(update={'citations': ('fiction',)}), t)
    # Empty selection is an advice display, not a failed business transaction.
    validate_answer(AgentStep(action='answer', reply='目前还需要核实距离。', intent='preview'), t)


def test_historical_owned_detail_revalidates_current_conditions_once(monkeypatch):
    from uuid import uuid4

    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing

    from api.domain.conversation_agent import ReadHome
    from api.domain.search import CandidateEligibility
    from api.services import conversation_tools as module
    from api.services.enrichment import EnrichmentNotFoundError, EnrichmentService

    row = _listing(eligibility=CandidateEligibility.NEEDS_CONFIRMATION, rent=900)
    key = row.listing_id
    t = ConversationTools(ConversationContext(preferences=PreferenceState(),
        historical_candidate_refs=[{'listing_id': str(key), 'title': 'prior candidate'}]),
        message='这套两个人多少钱', message_id='next')
    calls = []
    # The real query returns typed current rows with observation provenance;
    # old historical references supply IDs, not replacement source objects.
    result = inventory(row)
    def search(session, request, **kwargs):
        assert kwargs['only_listing_ids'] == (key,)
        calls.append(request)
        return result
    monkeypatch.setattr(module, 'search_listings', search)
    monkeypatch.setattr(module, 'rank_search_result', lambda state, rows: rows)
    def no_geo(*args):
        raise EnrichmentNotFoundError('missing')
    monkeypatch.setattr(EnrichmentService, 'listing_payload', no_geo)
    one = t.execute(ReadHome(tool='listings.detail', listing_id=key))
    two = t.execute(ReadHome(tool='listings.detail', listing_id=key))
    assert one['search_revalidation']['executed_criteria']['advisor_policy']
    assert one['search_revalidation']['scope'] == 'owned_historical_subset_not_inventory'
    assert two['search_revalidation'] is None
    assert len(calls) == 1
    assert one['listing']['listing_id'] == str(key)
    assert one['listing']['observation_id'] == str(row.observation_id)
    assert one['listing']['rental_decision']['listing_id'] == str(key)
    assert one['listing']['rental_decision']['observation_id'] == str(row.observation_id)
    assert one['listing']['claim_assessment']['live_availability'] == 'not_checked'
    assert one['listing']['evidence_authority']['source_excerpt'] == 'advertisement_claims_not_independently_verified'
    assert t.search_is_partial
    with pytest.raises(ValueError, match='LISTING_OUTSIDE_CURRENT_SEARCH'):
        t.execute(ReadHome(tool='listings.detail', listing_id=uuid4()))


def test_arbitrary_or_reset_historical_ids_cannot_trigger_reads():
    from uuid import uuid4

    from api.domain.conversation_agent import ReadHome

    key = uuid4()
    t = tools('重新开始')
    with pytest.raises(ValueError, match='SEARCH_CURRENT_PREFERENCES_FIRST'):
        t.execute(ReadHome(tool='listings.detail', listing_id=key))
    t.historical_listing_ids.add(key)
    t.execute(UpdatePreferences(tool='preferences.propose', reset_search=True))
    with pytest.raises(ValueError, match='SEARCH_CURRENT_PREFERENCES_FIRST'):
        t.execute(ReadHome(tool='listings.detail', listing_id=key))


def test_cross_turn_destination_refinement_uses_same_field_and_current_literal():
    initial = tools("我在NUS上学，预算最多1400")
    initial.execute(UpdatePreferences(tool="preferences.propose", operations=[
        {"f":"destination.school","v":"NUS","s":"hard","q":"我在NUS上学"},
        {"f":"budget.max_monthly_sgd","v":1400,"s":"hard","q":"预算最多1400"},
    ]))
    current = ConversationTools(ConversationContext(preferences=initial.state),
        message="平时去Kent Ridge校区，不是Bukit Timah", message_id="campus-2")
    result = current.execute(UpdatePreferences(tool="preferences.propose", operations=[
        {"f":"destination.school","v":"NUS Kent Ridge校区","s":"hard","q":current.message},
    ]))
    assert result["status"] == "staged_not_committed"
    assert {v.field.value:v.value for v in current.state.values} == {
        "destination.school":"NUS Kent Ridge校区", "budget.max_monthly_sgd":1400,
    }
    assert {v.field.value:v.value for v in initial.state.values}["destination.school"] == "NUS"
    school = next(v for v in current.state.values if v.field.value == "destination.school")
    assert school.source_message_id == "campus-2" and school.evidence_text == current.message


@pytest.mark.parametrize("field,value,reset", [
    ("destination.school","NTU Kent Ridge校区",False),
    ("destination.workplace","NUS Kent Ridge校区",False),
    ("location.area","NUS Kent Ridge校区",False),
    ("destination.school","NUS invented building Kent Ridge校区",False),
    ("destination.school","NUS Kent Ridge校区",True),
])
def test_refinement_cannot_invent_parent_detail_cross_field_or_restore_reset(field,value,reset):
    initial=tools("我在NUS上学")
    initial.execute(UpdatePreferences(tool="preferences.propose",operations=[
        {"f":"destination.school","v":"NUS","s":"hard","q":initial.message}]))
    current=ConversationTools(ConversationContext(preferences=initial.state),
        message="重新找房，去Kent Ridge校区",message_id="refine-boundary")
    before=current.state.model_dump(mode="json")
    with pytest.raises(ValueError,match="ENTITY_VALUE_REQUIRES_USER_LITERAL"):
        current.execute(UpdatePreferences(tool="preferences.propose",reset_search=reset,
            reset_quote="重新找房" if reset else None,operations=[
                {"f":field,"v":value,"s":"hard","q":current.message}]))
    assert current.state.model_dump(mode="json")==before


def test_backend_binds_named_route_handles_without_waiving_route_validation():
    from api.services.conversation_agent import bind_execution_evidence
    t = tools()
    t.sources["source-1"] = {"tool": "journey.plan"}
    answer = AgentStep(action="answer", reply="参考约42分钟", travel_references=[{
        "text": "参考约42分钟", "kind": "verified_measurement", "minutes": 42,
        "metric": "total", "source": "source-1", "itinerary_index": 0}])
    bound = bind_execution_evidence(answer, t)
    assert bound.citations == ("source-1",)
    # A known handle alone is not successful route evidence.
    with pytest.raises(ValueError, match="UNSUPPORTED_TRAVEL_MEASUREMENT"):
        validate_answer(bound, t)
    t.sources.clear()
    with pytest.raises(ValueError, match="SOURCE_NOT_OBSERVED"):
        bind_execution_evidence(answer, t)
