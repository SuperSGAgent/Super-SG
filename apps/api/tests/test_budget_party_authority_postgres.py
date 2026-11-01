"""Isolated leased refusal/save/reload/replay; no provider or live model calls."""
import json
from types import SimpleNamespace

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)

from api.domain.conversation_agent import FinalAnswer, UpdatePreferences
from api.llm.contracts import GenerationResult, GenerationUsage
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun, UserTask
from api.routes import rental_chat
from api.services.conversation_tools import ConversationTools
from api.services.rental_preferences import (
    RentalPreferenceService,
    RentalPreferenceValidationError,
)


def typed_runtime(harness, monkeypatch):
    """Raw tool args use active schema; answer review reuses only prose, no tools."""
    answers = []

    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            harness.calls.append(kwargs)
            if kwargs['schema_name'] == 'rental_agent_answer_review':
                action = answers[-1].copy()
            else:
                action = harness.actions.pop(0)
                if action.get('action') == 'answer':
                    answers.append(action.copy())
            if kwargs['response_model'] is FinalAnswer:
                action = {k: v for k, v in action.items() if k != 'action'}
            return SimpleNamespace(value=kwargs['response_model'].model_validate(action),
                generation=GenerationResult(content=json.dumps(action, ensure_ascii=False), model='offline-no-provider',
                    usage=GenerationUsage(input_tokens=100, output_tokens=100, total_tokens=200)), fallback_used=False)

    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)


def only_preferences(monkeypatch):
    original=ConversationTools.execute
    observed=[]
    def execute(self,call,**kwargs):
        observed.append(call.tool)
        assert call.tool=='preferences.propose', 'No discovery, routes or external tools authorized in this fixture'
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    return observed


@pytest.mark.parametrize('message,changes',[
    ('如果预算1800，我就想租得宽敞一点。',{'budget_ceiling_sgd':1800,'evidence_clauses':{'budget_ceiling_sgd':0}}),
    ('如果两个人住会怎样？',{'occupants':2,'evidence_clauses':{'occupants':0}}),
])
def test_actual_leased_hypothetical_proposal_is_refused_without_saved_values_and_replay_is_inert(agent,monkeypatch,message,changes):  # noqa: F811
    repair_only_review(monkeypatch)
    typed_runtime(agent,monkeypatch)
    observed=only_preferences(monkeypatch)
    agent.actions.extend([{'action':'tools','calls':[{'tool':'preferences.propose',**changes}]},
        {'action':'answer','reply':'这只是假设，本轮没有保存或更改实际条件。','intent':'advise'}])
    response=post(agent,message,message_id='hypo-refusal')
    assert response.status_code==200,response.text
    body=response.json()
    assert not body['preference_state']['values']
    assert observed==['preferences.propose']
    assert 'nonactual_requirement_evidence' in body['conversation_agent']['errors']
    assert ('保持不变' in body['reply'] or '保存' in body['reply']
            and any(s in body['reply'] for s in ('未', '没有', '不')))
    # The closure may explicitly say it will NOT treat rejected edits as 已保存.
    # Its unchanged/non-save assertion above, durable empty state and failed
    # tool receipt below are the authority, not a negation-blind substring.
    with agent.factory() as session:
        task=session.get(UserTask,agent.task)
        assert task.preference_state==body['preference_state']
        runs=list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==body['workflow_run_id'])))
        assert [r.tool_name for r in runs]==['preferences.propose']
        assert all(r.status!='succeeded' for r in runs)
    count=len(agent.calls)
    replay=post(agent,message,message_id='hypo-refusal')
    assert replay.json()['replayed'] and len(agent.calls)==count
    assert replay.json()['preference_state']==body['preference_state']


@pytest.mark.parametrize('message,actual_evidence,hypothetical_evidence', [
    ('实际预算改为1400，实际就我一个人住。如果将来两个人住，预算可能1800。',
     {'budget_ceiling_sgd': 0, 'occupants': 1}, {'budget_ceiling_sgd': 3, 'occupants': 2}),
    (('My actual budget is 1400 and I am moving in alone. If two of us moved in later, '
      'the budget might be 1800. Keep the actual one-person search.'),
     {'budget_ceiling_sgd': 0, 'occupants': 0}, {'budget_ceiling_sgd': 1, 'occupants': 0}),
])
def test_leased_actual_delta_survives_later_rejected_same_message_world_and_reload(
        agent,monkeypatch,message,actual_evidence,hypothetical_evidence):  # noqa: F811
    repair_only_review(monkeypatch)
    typed_runtime(agent,monkeypatch)
    observed=only_preferences(monkeypatch)
    agent.actions.extend([
        {'action':'tools','calls':[{'tool':'preferences.propose','budget_ceiling_sgd':1400,'occupants':1,
            'evidence_clauses':actual_evidence}]},
        {'action':'tools','calls':[{'tool':'preferences.propose','budget_ceiling_sgd':1800,'occupants':2,
            'evidence_clauses':hypothetical_evidence}]},
        {'action':'answer','reply':'本轮只保留实际1400预算和一人条件，假设的1800和两人未保存。','intent':'advise'},
    ])
    response=post(agent,message,message_id='actual-and-hypo')
    assert response.status_code==200,response.text
    body=response.json()
    assert {v['field']:v['value'] for v in body['preference_state']['values']}=={'budget.max_monthly_sgd':1400,'household.occupants':1}
    assert observed==['preferences.propose','preferences.propose']
    assert 'nonactual_requirement_evidence' in body['conversation_agent']['errors']
    for value in body['preference_state']['values']:
        assert value['source_message_id']=='actual-and-hypo'
        assert message[slice(*value['evidence_span'])]==value['evidence_text']
    with agent.factory() as session:
        assert session.get(UserTask,agent.task).preference_state==body['preference_state']
        turn=session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id==agent.task,
            RentalPreferenceTurn.client_message_id=='actual-and-hypo'))
        assert turn and turn.preference_state==body['preference_state']
        assert {op['field']:op['value'] for op in turn.patch['operations']}=={'budget.max_monthly_sgd':1400,'household.occupants':1}
        runs = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert len(runs) == 2
        assert all(run.tool_name == 'preferences.propose' for run in runs)
        assert sorted(run.status for run in runs) == ['failed', 'succeeded']
    count=len(agent.calls)
    replay=post(agent,message,message_id='actual-and-hypo')
    assert replay.json()['replayed'] and len(agent.calls)==count
    assert replay.json()['preference_state'] == body['preference_state']


@pytest.mark.parametrize('message,field,value,quote',[
    ('如果预算1800，我就想租得宽敞一点。','budget.max_monthly_sgd',1800,'如果预算1800'),
    ('如果两个人住会怎样？','household.occupants',2,'如果两个人住会怎样'),
])
def test_actual_database_commit_entry_cannot_persist_a_direct_nonactual_patch(agent,message,field,value,quote):  # noqa: F811
    with agent.factory.begin() as session:
        task=session.get(UserTask,agent.task)
        before=task.preference_state.copy()
        patch=UpdatePreferences(tool='preferences.propose',operations=[{'f':field,'v':value,'s':'hard','q':quote}]).patch(0,'direct-commit',message)
        with pytest.raises(RentalPreferenceValidationError,match='actual owned assertion'):
            RentalPreferenceService(session).commit(user_id=USER_ID,task_id=agent.task,
                client_message_id='direct-commit',base_revision=0,message=message,digest='0'*64,
                patch=patch,proposed_profile=None,proposed_ready=False,assistant_reply='只是讨论假设。',
                model='offline',release_id=None,fallback_used=False,agent_managed=True)
        assert task.preference_state==before
    with agent.factory() as session:
        assert session.get(UserTask,agent.task).preference_state==before
        assert not session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id==agent.task))
