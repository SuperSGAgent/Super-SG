"""Actual native-business entry, SQL save/rejection and timeout recovery whole-value proof."""
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_amenity_value_grounding import CASES
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_rental_accepted_amenities_postgres import author_runtime as structured_author

from api.config import settings
from api.domain.preferences import PreferenceState
from api.llm.contracts import GenerationResult, GenerationUsage
from api.llm.releases import environment_release
from api.persistence.models import RentalWorkflowEvent, UserTask
from api.routes import rental_chat


def native_author(agent,monkeypatch):  # noqa: F811
    structured_author(agent,monkeypatch)
    endpoint=environment_release().primary
    monkeypatch.setattr(settings,'RENTAL_AGENT_NATIVE_TOOLS_ENABLED',True)
    monkeypatch.setattr(settings,'RENTAL_AGENT_NATIVE_QUALIFIED_ENDPOINTS',endpoint.base_url.rstrip('/')+'#'+endpoint.model)
    original=rental_chat.AgentRuntime
    names={'preferences.propose':'update_requirements','listings.search':'search_listings','listings.detail':'read_listing','commute.compare':'compare_commutes'}
    class Runtime(original):
        def generate_tools(self,**kwargs):
            agent.calls.append(kwargs)
            action=agent.actions.pop(0) if agent.actions else {'action':'answer','reply':'仅讨论，不改变其他条件。'}
            if isinstance(action,Exception):
                raise action
            if action['action']=='tools':
                calls=[{'id':f'native-owned-{index}','type':'function','function':{'name':names[call['tool']],
                    'arguments':json.dumps({k:v for k,v in call.items() if k!='tool'},ensure_ascii=False)}} for index,call in enumerate(action['calls'])]
            else:
                calls=[{'id':'native-owned-answer','type':'function','function':{'name':'respond',
                    'arguments':json.dumps({k:v for k,v in action.items() if k not in {'action','calls'}},ensure_ascii=False)}}]
            return SimpleNamespace(generation=GenerationResult(content=json.dumps({'role':'assistant','content':None,'tool_calls':calls},ensure_ascii=False),
                model='offline-native-whole-value',usage=GenerationUsage(total_tokens=100)),fallback_used=False)
    monkeypatch.setattr(rental_chat,'AgentRuntime',Runtime)


NATIVE_CASES=CASES+[
    {'id':'other-device-use','variant':0,'message':'卧室必须有冷气，某种设备允许全天24小时使用',
        'selected_quote':'卧室必须有冷气，某种设备允许全天24小时使用',
        'proposed_value':'卧室必须有冷气，并且必须允许全天24小时使用','expected_accept':False},
    {'id':'unknown-invented','variant':0,'message':'必须有游泳池','selected_quote':'必须有游泳池',
        'proposed_value':'游泳池和冰箱','expected_accept':False},
    {'id':'unknown-owned','variant':0,'message':'必须有游泳池','selected_quote':'必须有游泳池',
        'proposed_value':'游泳池','expected_accept':True},
    {'id':'facility-synonym','variant':0,'message':'必须有空调','selected_quote':'必须有空调',
        'proposed_value':'有冷气','expected_accept':True},
]


@pytest.mark.parametrize('case',NATIVE_CASES,ids=lambda case:case['id']+str(case['variant']))
def test_actual_native_public_save_rejects_all_ungrounded_value_atoms(agent,monkeypatch,case):  # noqa: F811
    native_author(agent,monkeypatch)
    accept=case.get('expected_accept',case['id'] in {'V04','V05'} or case['id']=='V08' and case['variant']==0)
    arguments={'amenities_preference':case['proposed_value']}
    # Complete explicitly selected quotes use the existing whole-report default;
    # clipped evidence uses the actual native source-clause selector.
    if case['selected_quote']!=case['message']:
        from api.domain.conversation_agent import source_clauses
        indexes=[i for i,clause in enumerate(source_clauses(case['message'])) if case['selected_quote'] in clause]
        assert len(indexes)==1
        arguments['evidence_clauses']={'amenities_preference':indexes[0]}
    agent.actions.extend([{'action':'tools','calls':[{'tool':'preferences.propose',**arguments}]},
        {'action':'answer','reply':'已根据实际原话处理，其他条件不变。'}])
    message_id='native-whole-value-'+case['id']+str(case['variant'])
    response=post(agent,case['message'],message_id=message_id)
    assert response.status_code==200,response.text
    body=response.json()
    with agent.factory() as session:
        started=session.scalar(select(RentalWorkflowEvent.payload).where(RentalWorkflowEvent.run_id==body['workflow_run_id'],RentalWorkflowEvent.event_type=='agent.started'))
        assert started['protocol']=='native_tools'
        state=PreferenceState.model_validate(session.get(UserTask,agent.task).preference_state)
        saved=next((p for p in state.values if p.field=='amenities'),None)
        assert bool(saved) is accept,body
        if saved:
            assert saved.value==case['proposed_value']
            assert saved.evidence_text==case['selected_quote']
            assert case['message'][slice(*saved.evidence_span)]==saved.evidence_text
            if case['id']=='V04':
                from test_rental_decision_pipeline import room

                from api.domain.rental_decision import decision_evidence
                for description,expected in [('房间有空调，某种设备允许全天24小时使用。','needs_source'),
                        ('房间有空调，允许全天24小时使用。','pass'),('房间有空调，晚上只开8小时。','conflict')]:
                    d=decision_evidence(room(description=description),state)
                    assert next(c.outcome for c in d.conditions if c.required_value=='aircon_24_hour_use')==expected
            if case['id']=='unknown-owned':
                from test_rental_decision_pipeline import room

                from api.domain.rental_decision import decision_evidence
                d=decision_evidence(room(description='普通房有游泳池广告。'),state)
                assert any(c.topic=='room_amenity' and c.outcome=='needs_source' for c in d.conditions)
        else:
            assert body['conversation_agent']['errors'],body
    count=len(agent.calls)
    replay=post(agent,case['message'],message_id=message_id)
    assert replay.json()['replayed'] and replay.json()['reply']==body['reply'] and len(agent.calls)==count


def test_actual_native_accepted_value_uses_same_qualification_after_real_final_author_timeout(agent,monkeypatch):  # noqa: F811
    import test_rental_accepted_amenities_postgres as existing
    monkeypatch.setattr(existing,'author_runtime',native_author)
    existing.test_actual_hard_amenity_saved_and_qualified_on_normal_and_recovery(agent,monkeypatch,forced_timeout=True,unknown=False)
