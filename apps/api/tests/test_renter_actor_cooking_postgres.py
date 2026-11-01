"""Actual second malformed payload -> leased save -> owned reload and screening."""
import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_rental_decision_pipeline import room
from test_rental_natural_arguments_postgres import typed_runtime
from test_renter_actor_cooking import ENVELOPE, GOLD, previous

from api.domain.cooking_need import effective_cooking_minimum
from api.domain.preference_identity import state_identity
from api.domain.rental_decision import decision_evidence
from api.domain.rental_user_choices import project_user_choices
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun, UserTask
from api.services.conversation_context import load_conversation_context
from api.services.rental_search import search_request_for_preferences


def seed_owned_predecessor(harness):
    original = previous()
    with harness.factory.begin() as session:
        task = session.get(UserTask,harness.task)
        task.preference_state=original.model_dump(mode='json')
        task.preference_revision=original.revision
        task.conversation_turn_sequence=1
        session.add(RentalPreferenceTurn(task_id=harness.task,
            client_message_id=original.values[0].source_message_id,request_hash='0'*64,sequence=1,
            base_preference_revision=0,resulting_preference_revision=original.revision,
            user_message=GOLD['previous_message'],assistant_reply='已保留当前两人条件。',
            patch={'operations':[]},preference_state=original.model_dump(mode='json'),model='retained-fixture',
            response_payload={'conversation_agent':{'notes':GOLD['previous_response']['notes'],
                'final_answer_valid':True,'context_epoch_start_turn':0}}))


@pytest.mark.parametrize('attempt',[0,1])
def test_actual_rejected_business_payload_saves_new_actual_actor_and_durable_normal_cooking(agent,monkeypatch,attempt):  # noqa: F811
    repair_only_review(monkeypatch)
    seed_owned_predecessor(agent)
    typed_runtime(agent,monkeypatch)
    agent.actions.extend([GOLD['proposals'][attempt],{'action':'answer','reply':'本轮只保存更正，不查新房或路线。','intent':'update'}])
    response=post(agent,GOLD['message'],revision=previous().revision,message_id='actor-correction')
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert not body['conversation_agent']['errors']
    assert body['conversation_agent']['tool_calls']==1
    with agent.factory() as session:
        task=session.get(UserTask,agent.task)
        assert task.preference_state==body['preference_state']
        context=load_conversation_context(session,user_id=USER_ID,task_id=agent.task)
        state=context.preferences
        assert effective_cooking_minimum(state)=='normal'
        assert state_identity(state)!=state_identity(previous())
        values={v.field.value:v for v in state.values}
        assert values['household.occupants'].value==1
        assert values['cooking.required'].value is True
        assert values['cooking.required'].evidence_text==ENVELOPE
        assert values['cooking.required'].source_message_id=='actor-correction'
        assert GOLD['message'][slice(*values['cooking.required'].evidence_span)]==ENVELOPE
        assert values['landlord_resident.accepted'].value is False
        for field in ('budget.max_monthly_sgd','commute.max_minutes','destination.school'):
            assert values[field].model_dump()==next(v for v in previous().values if v.field.value==field).model_dump()
        assert context.search_paused and context.pending_input is None
        notes={n.id:n for n in context.notes}
        assert all(notes[k].status=='withdrawn' for k in GOLD['proposals'][attempt]['calls'][0]['withdraw_context_ids'])
        reports=tuple(m['content'] for m in context.recent_dialogue if m['role']=='user')
        facts={f.topic:f for f in project_user_choices(reports)}
        assert facts['occupant_gender'].value=='male'
        assert facts['cooking'].value=='normal' and facts['cooking'].quote==ENVELOPE
        criteria=search_request_for_preferences(state).criteria
        assert next(c.target for c in criteria if c.type=='cooking_allowed') is True
        assert decision_evidence(room(description='只能小煮，不可炒菜'),state,reports=reports).automatic_route=='excluded_known_conflict'
        assert decision_evidence(room(description='允许正常做饭，无屋主同住'),state,reports=reports).automatic_route=='eligible_for_measurement'
        calls=list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==body['workflow_run_id'])))
        assert [c.tool_name for c in calls]==['preferences.propose']
        assert calls[0].status=='succeeded'
    count=len(agent.calls)
    replay=post(agent,GOLD['message'],revision=previous().revision,message_id='actor-correction')
    assert replay.json()['replayed'] and len(agent.calls)==count
