"""No-ID prose and short aliases cannot bypass the personal-search purpose gate."""
import pytest
from test_rental_advice_delivery import fixture

from api.domain.conversation_agent import AgentStep
from api.domain.rental_decision import RentalCondition
from api.services.rental_advice_delivery import source_bound_advice
from api.services.rental_completion import blocked_answer
from api.services.rental_progressive_gate import (
    progressive_answer,
    validate_personalized_delivery,
)


@pytest.mark.parametrize('reply',[
    '布莱德最适合你，直接选这个吧。',
    '荷兰通道只限女生，但我还是推荐给你。',
    '850那间最舒适，肯定有独立卫生间。',
    '目前找到最合适的是BView，放心选。',
    '你想要什么样的窗户？布莱德一定最匹配。',
    '还没比较完，你想更便宜还是更舒服？',
])
@pytest.mark.parametrize('intent',['ask','advise','preview','recommend'])
def test_no_listing_ids_or_ask_label_does_not_authorize_unbound_personal_reply(reply,intent):
    tools,_,_=fixture()
    answer=AgentStep(action='answer',intent=intent,reply=reply)
    with pytest.raises(ValueError,match='PERSONAL_DELIVERY_NOT_SOURCE_BOUND'):
        validate_personalized_delivery(answer,tools)


def test_canonical_typed_advice_survives_personal_delivery_boundary():
    tools,row,_=fixture()
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert answer is not None
    validate_personalized_delivery(answer,tools)


def test_exact_material_question_is_allowed_without_validation_side_effects():
    tools,row,d=fixture()
    unknown=d.model_copy(update={'eligibility':'needs_clarification','conditions':(
        RentalCondition(topic='occupant_gender',outcome='needs_user',field='description',
            quote='Female only',reference=f'observation:{row.observation_id}:description',required_value='female'),)})
    tools.decision=lambda _:unknown
    answer=progressive_answer(tools)
    assert answer and answer.intent=='ask'
    delivered=tools.delivered_progressive_question
    validate_personalized_delivery(answer,tools)
    assert tools.delivered_progressive_question is delivered
    del tools.delivered_progressive_question
    validate_personalized_delivery(answer,tools)
    assert not hasattr(tools,'delivered_progressive_question')
    with pytest.raises(ValueError,match='PERSONAL_DELIVERY_NOT_SOURCE_BOUND'):
        validate_personalized_delivery(answer.model_copy(update={
            'reply':answer.reply+'这套肯定适合你。'}),tools)


@pytest.mark.parametrize('change',['no_search','partial_detail','old_identity','foreign_task',
    'failed_search','missing_handle','old_catalog','paused','source_examples'])
def test_separate_no_discovery_pause_and_source_tasks_are_not_personal_comparison(change):
    tools,_,_=fixture()
    if change=='no_search':tools.observations.pop('ads')
    elif change=='partial_detail':tools.search_is_partial=True
    elif change=='old_identity':tools.search_identity='old'
    elif change=='foreign_task':tools.observations['ads']['binding']['task_id']='foreign'
    elif change=='failed_search':tools.observations['ads']['status']='failed'
    elif change=='missing_handle':tools.sources.pop('ads')
    elif change=='old_catalog':tools.observations['ads']['catalog_revision']='old'
    elif change=='paused':tools.search_paused=True
    elif change=='source_examples':tools.message='先列当前广告作例子，不判断适不适合我。'
    validate_personalized_delivery(AgentStep(action='answer',intent='ask',
        reply='你还想了解哪些一般租房知识？'),tools)


def test_unchanged_controlled_unfinished_step_is_allowed_but_not_invented_service_failure():
    tools,_,_=fixture()
    validate_personalized_delivery(blocked_answer(tools,'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED'),tools)
    with pytest.raises(ValueError,match='PERSONAL_DELIVERY_NOT_SOURCE_BOUND'):
        validate_personalized_delivery(blocked_answer(tools,'RENTAL.SELECTED_COMMUTE_UNAVAILABLE'),tools)
    # Intake is already complete: a redundant participant question is not a valid step.
    with pytest.raises(ValueError,match='PERSONAL_DELIVERY_NOT_SOURCE_BOUND'):
        validate_personalized_delivery(blocked_answer(tools,'RENTAL.INTAKE_REQUIRED'),tools)


def test_explicit_route_presentation_keeps_its_existing_independent_contract():
    from api.commute.answer_contracts import RoutePlan
    from api.commute.answer_validation import validate_travel_answer

    tools,_,_=fixture()
    answer=AgentStep(action='answer',intent='advise',reply='可核对路线选项。',
        citations=('unknown-route',),route_plans=(RoutePlan(source='unknown-route',purpose='options'),))
    validate_personalized_delivery(answer,tools)
    # This exemption cannot disable ordinary route provenance validation.
    with pytest.raises(ValueError):
        validate_travel_answer(answer,tools,identity=tools.search_identity)


def test_actual_failed_route_can_deliver_exact_service_failure_without_advertisement_push():
    tools,_,_=fixture()
    tools.observations['route']['status']='failed'
    tools.observations['route']['measured_reference_route']=False
    validate_personalized_delivery(blocked_answer(tools,'RENTAL.SELECTED_COMMUTE_UNAVAILABLE'),tools)
