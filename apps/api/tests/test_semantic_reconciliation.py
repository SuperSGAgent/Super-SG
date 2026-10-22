"""SPEC064 development contracts, not blind or overall intelligence scores."""
import pytest

from api.domain.preference_reconciliation import reconcile_patch
from api.domain.preferences import (
    PreferenceClarification,
    PreferenceOperation,
    PreferencePatch,
    PreferencePatchError,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.preferences import PreferenceField as F
from api.domain.requirement_semantics import normalized_frequency
from api.services.rental_extraction import (
    RentalPatchModelOutput,
    recover_model_preferences,
)
from api.services.rental_fallback import evidence_only_preference_fallback
from api.services.rental_search import search_request_for_preferences


def apply_text(message, state=None, operations=(), clarifications=()):
    state = state or PreferenceState()
    proposed = RentalPatchModelOutput(reply="fixture", patch=PreferencePatch(
        base_revision=state.revision, operations=operations, clarifications=clarifications))
    recovered, issues = recover_model_preferences(proposed, state=state,
        message=message, client_message_id="m")
    return apply_preference_patch(state, recovered.patch, client_message_id="m",
        user_message=message, proposed_profile=recovered.profile).state, issues


def operation(field, value, quote, strength="hard"):
    return PreferenceOperation(op="set", field=field, value=value, strength=strength,
        source_message_id="m", evidence_text=quote)


@pytest.mark.parametrize("text,canonical", [
    ("一周去办公室三天", "3/week"), ("每周上班四天", "4/week"),
    ("three days per week", "3/week"), ("two days a week", "2/week"),
    ("daily", "1/day"), ("每天", "1/day"), ("四天", None),
])
def test_frequency_normalization_preserves_period_across_languages(text, canonical):
    assert normalized_frequency(text) == canonical


def test_correct_translated_frequency_is_not_rejected_as_ungrounded():
    message = "一周去办公室三天"
    state, issues = apply_text(message, operations=(operation(F.COMMUTE_FREQUENCY,
        "three days per week", message, "soft"),))
    assert state.values[0].value == "3/week"
    assert state.values[0].evidence_text == message
    assert not state.pending_clarifications
    assert not issues


def test_ideal_budget_and_ceiling_have_separate_execution_semantics():
    message = "月租最好1500左右，最多不超过1700，通勤坐地铁或巴士45分钟内都行"
    state, _ = apply_text(message)
    values = {v.field: v for v in state.values}
    assert values[F.BUDGET_TARGET_MONTHLY_SGD].value == 1500
    assert values[F.BUDGET_TARGET_MONTHLY_SGD].strength == "soft"
    assert values[F.BUDGET_MAX_MONTHLY_SGD].value == 1700
    assert values[F.BUDGET_MAX_MONTHLY_SGD].strength == "hard"
    assert F.TRANSIT_MRT not in values
    assert not state.pending_clarifications
    criteria = {c.criterion_id: c for c in search_request_for_preferences(state).criteria}
    assert criteria["preference:budget"].kind.value == "HARD"
    assert criteria["preference:budget_target"].kind.value == "SOFT"
    assert criteria["preference:budget_target"].target == 1500


def test_household_cat_is_known_but_unit_permission_is_not_fabricated():
    text = "我们夫妻带一只猫"
    clarify = PreferenceClarification(field=F.POLICY_PETS, source_message_id="m",
        evidence_text=text, reason="是否要求房源允许宠物？")
    state, _ = apply_text(text, clarifications=(clarify,))
    values = {v.field: v for v in state.values}
    assert values[F.HOUSEHOLD_PETS].value == "cat"
    assert values[F.POLICY_PETS].value == "cat"
    assert values[F.POLICY_PETS].strength == "hard"
    assert not state.pending_clarifications
    assert not any(c.criterion_id == "preference:household.pets" for c in search_request_for_preferences(state).criteria)


@pytest.mark.parametrize("text", ["我们没有宠物", "We don't have pets"])
def test_no_pets_does_not_require_property_to_ban_pets(text):
    state, _ = apply_text(text)
    assert not any(v.field == F.POLICY_PETS for v in state.values)


def test_explicit_lower_bedroom_floor_resolves_without_atomic_patch_crash():
    state, _ = apply_text("我们夫妻带一只猫，想整租两房，月租上限3800，明年1月入住，租两年")
    message = "预算上限降到3500，两房可以退一步，一房也行，但不能跟别人合租；猫还是要带，做饭必须可以。入住改成明年2月，其他不变。"
    # Supply the model's explicit budget update independently of rule coverage.
    state, _ = apply_text(message, state, operations=(operation(F.BUDGET_MAX_MONTHLY_SGD,
        3500, "预算上限降到3500"),))
    values = {v.field: v for v in state.values}
    assert values[F.BUDGET_MAX_MONTHLY_SGD].value == 3500
    assert values[F.BEDROOMS_MINIMUM].value == 1
    assert values[F.RENTAL_MODE].value == "whole_unit"
    assert values[F.COOKING_REQUIRED].value is True
    assert values[F.COOKING_REQUIRED].strength == "hard"
    assert values[F.HOUSEHOLD_PETS].value == "cat"
    assert values[F.POLICY_PETS].value == "cat"
    assert values[F.MOVE_IN_DATE_RANGE].value["earliest"] == "2027-02-01"
    assert not state.pending_clarifications


def test_reducer_does_not_last_write_win_conflicting_caps():
    a = operation(F.BUDGET_MAX_MONTHLY_SGD, 1500, "上限1500")
    b = operation(F.BUDGET_MAX_MONTHLY_SGD, 1700, "上限1700")
    for items in [(a,b), (b,a)]:
        patch = reconcile_patch(base_revision=0, operations=items)
        assert not patch.operations
        assert len(patch.clarifications) == 1


def test_true_bedroom_ambiguity_does_not_become_model_guess():
    text = "两房或三房还没决定"
    state, _ = apply_text(text, operations=(operation(F.BEDROOMS_MINIMUM, 2, text),))
    assert not any(v.field == F.BEDROOMS_MINIMUM for v in state.values)
    assert any(v.field == F.BEDROOMS_MINIMUM for v in state.pending_clarifications)


def test_unquoted_budget_target_cannot_be_added_by_model():
    with pytest.raises(PreferencePatchError):
        apply_preference_patch(PreferenceState(), PreferencePatch(base_revision=0,
            operations=(operation(F.BUDGET_TARGET_MONTHLY_SGD, 1500, "预算最多1700", "soft"),)),
            client_message_id="m", user_message="预算最多1700", proposed_profile=None)


def test_fallback_never_constructs_update_and_question_for_same_field():
    result = evidence_only_preference_fallback(message="两房可以退一步，一房也行",
        state=PreferenceState(), client_message_id="m")
    assert not ({o.field for o in result.patch.operations} & {q.field for q in result.patch.clarifications})


def test_wire_and_recovery_share_reducer_for_known_workplace_not_route_precision():
    from api.services.rental_wire import CompactRentalOutput
    text = '工作在one-north'
    wire = CompactRentalOutput.model_validate({"base_revision": 0,
        "operations": [{"f": 'destination.workplace', "v": 'one-north', "s": 'hard', "q": text}],
        "clarifications": [{"f": 'destination.workplace', "q": text, "reason": '需要具体子园区以计算精确路线'}]})
    output = wire.canonical('m')
    fixed, _ = recover_model_preferences(output, state=PreferenceState(),
        message=text, client_message_id='m')
    state = apply_preference_patch(PreferenceState(), fixed.patch, client_message_id='m',
        user_message=text, proposed_profile=fixed.profile).state
    assert next(v.value for v in state.values if v.field == F.DESTINATION_WORKPLACE) == 'one-north'
    assert not state.pending_clarifications


@pytest.mark.parametrize('text', ['My ideal rent is S$1450, maximum S$1750',
    'Ideally the rent would be S$1450, maximum S$1750', '月租理想1450，最多1750'])
def test_money_goal_is_not_bound_to_one_surface_word_order(text):
    state, _ = apply_text(text, operations=(operation(F.BUDGET_TARGET_MONTHLY_SGD,
        1450, text.split(',')[0].split('，')[0], 'soft'),))
    assert next(v.value for v in state.values if v.field == F.BUDGET_TARGET_MONTHLY_SGD) == 1450
    assert not state.pending_clarifications


@pytest.mark.parametrize('reply', ['', ' ' * 3, 'acknowledged ' * 100])
def test_cosmetic_reply_does_not_discard_typed_semantic_patch(reply):
    from api.services.rental_wire import CompactRentalOutput
    wire = CompactRentalOutput.model_validate({'base_revision':0, 'reply':reply,
        'operations':[{'f':'budget.max_monthly_sgd','v':1800,'s':'hard','q':'最多1800'}]})
    canonical = wire.canonical('m')
    assert canonical.patch.operations[0].value == 1800
    assert any(i['reason'] == 'cosmetic_reply_normalized' for i in canonical._wire_issues)


def test_known_workplace_move_and_reference_frequency_survive_provider_failure():
    state, _ = apply_text('我在Raffles Place工作，租独立房间，最多1800')
    text = 'The office moved to City Hall. I go there two days per week. The rent limit and room requirement stay unchanged.'
    state, _ = apply_text(text, state)
    values = {v.field:v for v in state.values}
    assert values[F.DESTINATION_WORKPLACE].value == 'City Hall'
    assert values[F.COMMUTE_FREQUENCY].value == '2/week'
    assert values[F.BUDGET_MAX_MONTHLY_SGD].value == 1800


def test_workplace_entity_does_not_swallow_next_clause_preference():
    state, _ = apply_text('I work at City Hall and prefer a 35-minute commute.')
    assert next(v.value for v in state.values if v.field == F.DESTINATION_WORKPLACE) == 'City Hall'


def test_explicit_english_cancellation_does_not_leave_hard_bathroom():
    state, _ = apply_text('I need a private room in Novena, maximum S$1900. A private bathroom is required.')
    state, _ = apply_text('A private bathroom is no longer required. Cooking must be allowed.', state,
        operations=(operation(F.PRIVATE_BATHROOM_REQUIRED,False,'A private bathroom is no longer required.'),))
    values = {v.field:v for v in state.values}
    assert values[F.PRIVATE_BATHROOM_REQUIRED].value is False
    assert values[F.COOKING_REQUIRED].value is True
    assert not any(c.type=='private_bathroom' for c in search_request_for_preferences(state).criteria)
    assert not state.pending_clarifications


def test_factual_cooking_query_is_answered_without_becoming_hard_condition():
    from test_rental_advisor_dialogues import inventory

    from api.services.rental_advisor import choose_decision
    text = '我们两人整租两房，最多4200，Tampines附近。如果广告没写能不能做饭，你能确定吗？'
    clarify = PreferenceClarification(field=F.POLICY_COOKING, source_message_id='m',
        evidence_text='如果广告没写能不能做饭，你能确定吗？', reason='需要核实')
    state, _ = apply_text(text, clarifications=(clarify,))
    assert not state.pending_clarifications
    assert not any(v.field in {F.POLICY_COOKING,F.COOKING_REQUIRED} for v in state.values)
    reply = choose_decision(state,text,inventory()).summary
    assert '不能确定' in reply and '核实' in reply


def test_soft_bonus_is_not_converted_to_hard_requirement_or_removed():
    state, _ = apply_text('Utilities included would be a bonus, not a requirement',
        operations=(operation(F.UTILITIES_INCLUDED_REQUIRED,False,
            'Utilities included would be a bonus, not a requirement','soft'),))
    pref = next(v for v in state.values if v.field==F.UTILITIES_INCLUDED_REQUIRED)
    assert pref.value is True and pref.strength=='soft'
    assert not state.pending_clarifications


def test_unselected_school_is_not_a_precision_question_before_area_search():
    from test_rental_advisor_dialogues import inventory

    from api.services.rental_advisor import choose_decision
    state,_ = apply_text('一家四口，整租三房，月租最多5000，想住在Bishan',
        operations=(operation(F.LOCATION_AREA,'Bishan','想住在Bishan'),))
    state=state.model_copy(update={'pending_clarifications':(PreferenceClarification(
        field=F.DESTINATION_SCHOOL,source_message_id='m', evidence_text='学校具体哪所还没定',reason='需明确学校'),)})
    d=choose_decision(state,'学校具体哪所还没定',inventory('primary'))
    assert not d.questions and d.action=='preview'
    assert F.DESTINATION_SCHOOL in d.blockers


def test_auxiliary_do_in_another_sentence_does_not_turn_bonus_into_cost_question():
    from api.domain.consultation_context import consultation_packet
    assert not consultation_packet('We do not have pets. Utilities included would be a bonus, not a requirement.').information_topics


@pytest.mark.parametrize('quote', ['Ideally, rent would be S$1450', 'My ideal rent is S$1,450'])
def test_valid_model_target_does_not_depend_on_fallback_surface_parser(quote):
    state, _ = apply_text(quote, operations=(operation(F.BUDGET_TARGET_MONTHLY_SGD,1450,quote,'soft'),))
    assert next(v.value for v in state.values if v.field==F.BUDGET_TARGET_MONTHLY_SGD)==1450


@pytest.mark.parametrize('phrase', ['Next April', 'next December'])
def test_explicit_english_month_is_a_calendar_month(phrase):
    from datetime import date

    from api.domain.requirement_semantics import relative_calendar_month
    value=relative_calendar_month(phrase+' is our move-in month.',today=date(2026,10,22))
    assert value['earliest'] in ('2027-04-01','2026-12-01')


@pytest.mark.parametrize('phrase', ['early next April', 'late next December', 'next April 15', 'next April or next June'])
def test_coarse_or_alternate_english_date_does_not_invent_whole_month(phrase):
    from api.domain.requirement_semantics import relative_calendar_month
    assert relative_calendar_month(phrase) is None


def test_known_workplace_does_not_require_nearby_residence_as_another_answer():
    from test_rental_advisor_dialogues import inventory

    from api.services.rental_advisor import choose_decision
    state,_ = apply_text('我一个人租独立房间，上限1700，工作在one-north，希望45分钟内到办公室')
    state=state.model_copy(update={'pending_clarifications':(PreferenceClarification(
        field=F.LOCATION_AREA,source_message_id='m',evidence_text='住所不用在公司附近',reason='需确定居住范围'),)})
    decision=choose_decision(state,'住所不用在公司附近',inventory('primary'))
    assert not decision.questions and decision.action=='preview'
    assert F.LOCATION_AREA in decision.blockers


def test_moving_in_named_month_does_not_require_arbitrary_day_boundaries():
    text='Family of three, whole two-bedroom home in Bishan, maximum S$4700, moving in next February.'
    clarify=PreferenceClarification(field=F.MOVE_IN_DATE_RANGE,source_message_id='m',
        evidence_text='moving in next February',reason='需要最早最晚日期')
    state,_=apply_text(text,clarifications=(clarify,))
    assert next(v.value for v in state.values if v.field==F.MOVE_IN_DATE_RANGE)['earliest']=='2027-02-01'
    assert not state.pending_clarifications


def test_untrusted_cosmetic_reply_shape_is_never_used_as_semantic_authority():
    from api.services.rental_wire import CompactRentalOutput
    for reply in [None, {}, [], 42]:
        wire=CompactRentalOutput.model_validate({'base_revision':0,'reply':reply,
            'operations':[{'f':'budget.max_monthly_sgd','v':1800,'s':'hard','q':'最多1800'}]})
        assert wire.canonical('m').patch.operations[0].value==1800
        assert wire.reply=='已记下。'


def test_proposed_place_retains_housing_role_even_outside_local_catalog():
    text='I live alone and need a private bedroom near Little India.'
    state,_=apply_text(text,operations=(operation(F.DESTINATION_FREQUENT,'Little India','near Little India','soft'),))
    fields={v.field:v for v in state.values}
    assert fields[F.LOCATION_AREA].value=='Little India'
    assert F.DESTINATION_FREQUENT not in fields
    assert search_request_for_preferences(state).soft_locations==('Little India',)


def test_negated_home_reference_is_not_rewritten_as_residence():
    from api.domain.requirement_semantics import affirmed_residential_reference
    assert not affirmed_residential_reference("I do not want to live near Little India",'Little India')
    assert affirmed_residential_reference('I work in Bishan and need a room near Bishan','Bishan')


def test_whole_unit_capacity_does_not_reuse_room_only_policy():
    state,_=apply_text('我们两人整租一房',operations=(operation(F.TWO_OCCUPANTS_REQUIRED,True,'我们两人整租一房'),))
    request=search_request_for_preferences(state)
    assert not any(c.type=='two_occupants_allowed' for c in request.criteria)
    assert sum(c.type=='minimum_supported_occupants' for c in request.criteria)==1


def test_generic_evaluation_scopes_two_person_permission_to_capacity_for_whole_unit():
    from datetime import UTC, datetime
    from uuid import uuid4

    from api.domain.advisor_facts import PreferenceFact
    from api.domain.candidate_evaluation import ListingFactEvidence, evaluate_candidate
    now=datetime.now(UTC)
    pref=PreferenceFact(field=F.TWO_OCCUPANTS_REQUIRED,value=True,strength='hard',status='confirmed',task_revision=1)
    facts={'max_occupants':ListingFactEvidence(value=2,status='present',reference='capacity',revision='1',observed_at=now)}
    whole=evaluate_candidate(listing_id=uuid4(),preferences=(pref,),facts=facts,catalog_revision='1',as_of=now,listing_type='whole_unit')
    shared=evaluate_candidate(listing_id=uuid4(),preferences=(pref,),facts=facts,catalog_revision='1',as_of=now,listing_type='shared')
    assert whole.group=='verified'
    assert shared.group=='needs_verification'


def test_equivalent_legacy_cooking_alias_does_not_survive_canonical_cancellation():
    from api.domain.preferences import PreferenceValue
    state=PreferenceState(values=(PreferenceValue(field=F.POLICY_COOKING,value='allowed',strength='hard',source_message_id='old',evidence_text='必须可以做饭'),))
    state,_=apply_text('不需要做饭了',state,operations=(operation(F.COOKING_REQUIRED,False,'不需要做饭了'),))
    assert not any(v.field==F.POLICY_COOKING for v in state.values)
    assert not any(c.type in ('cooking_allowed','policy.cooking') for c in search_request_for_preferences(state).criteria)


def test_nuanced_cooking_policy_is_not_erased_as_a_boolean_alias():
    from api.domain.preferences import PreferenceValue
    state=PreferenceState(values=(
        PreferenceValue(field=F.POLICY_COOKING,value='light cooking only',strength='hard',source_message_id='old',evidence_text='light cooking only'),
        PreferenceValue(field=F.COOKING_REQUIRED,value=True,strength='hard',source_message_id='old',evidence_text='Cooking must be allowed'),))
    assert any(c.type=='policy.cooking' for c in search_request_for_preferences(state).criteria)


def test_concession_lowers_bedroom_floor_without_authorizing_still_smaller_homes():
    state,_=apply_text('一家四口整租三房，最多5300')
    text='两房也能接受，预算上限改成5100'
    state,issues=apply_text(text,state,operations=(operation(F.BEDROOMS_MINIMUM,2,'两房也能接受','soft'),))
    pref=next(v for v in state.values if v.field==F.BEDROOMS_MINIMUM)
    assert pref.value==2 and pref.strength=='hard'
    assert any(i['reason']=='explicit_strength_mismatch' for i in issues)
    assert any(c.type=='minimum_bedroom_count' and c.kind=='HARD' and c.target==2 for c in search_request_for_preferences(state).criteria)


def test_household_size_cannot_be_softened_into_accepting_insufficient_capacity():
    state,_=apply_text('一家四口',operations=(operation(F.HOUSEHOLD_OCCUPANTS,4,'一家四口','soft'),))
    pref=next(v for v in state.values if v.field==F.HOUSEHOLD_OCCUPANTS)
    assert pref.value==4 and pref.strength=='hard'
