"""Only model-selected place tools run; results do not edit a saved destination."""
import pytest
from rental_chat_test_support import postgres_engine as postgres_engine  # noqa: PLC0414
from sqlalchemy import select
from test_conversation_agent_postgres import agent as agent  # noqa: PLC0414
from test_conversation_agent_postgres import post

from api.enrichment.domain import AddressCandidate, AddressResolution
from api.enrichment.providers import AddressProviderError, OneMapAddressProvider
from api.persistence.models import RentalWorkflowToolRun


@pytest.mark.parametrize('mode',['ambiguous','unique','unavailable'])
def test_typed_place_lookup_preserves_goal_and_replay_does_not_requery(agent,monkeypatch,mode):
    agent.actions.extend([
        {'action':'tools','calls':[{'tool':'preferences.propose','operations':[{'f':'destination.school','v':'SMU','s':'hard','q':'SMU'}]}]},
        {'action':'answer','reply':'已保留SMU学校背景。'}])
    first=post(agent,'我在SMU上学').json();assert first['conversation_agent']['final_answer_valid']
    calls=[]
    def lookup(self,query):
        calls.append(query)
        if mode=='unavailable':raise AddressProviderError('unavailable')
        return AddressResolution(query_text=query,precision='area' if mode=='ambiguous' else 'building',ambiguous=mode=='ambiguous',candidates=[AddressCandidate(address='NUS KENT RIDGE',latitude=1.29,longitude=103.78)])
    monkeypatch.setattr(OneMapAddressProvider,'resolve',lookup)
    reply='本次地点查询失败，原学校保持不变。' if mode=='unavailable' else '地点资料返回NUS KENT RIDGE，未确认具体入口，原学校保持不变。'
    agent.actions.extend([{'action':'tools','calls':[{'tool':'places.lookup','query':'NATIONAL UNIVERSITY OF SINGAPORE'}]},{'action':'answer','reply':reply}])
    r=post(agent,'插问一下NUS在哪里',revision=first['preference_revision'],message_id='place-question')
    assert r.status_code==200,r.text
    body=r.json();assert body['conversation_agent']['final_answer_valid'] and body['reply']==reply
    values={v['field']:v['value'] for v in body['preference_state']['values']};assert values=={'destination.school':'SMU'}
    assert calls==['NATIONAL UNIVERSITY OF SINGAPORE']
    with agent.factory() as s:
        tools=list(s.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.task_id==agent.task,RentalWorkflowToolRun.tool_name=='places.lookup')))
        assert len(tools)==1 and tools[0].status==('failed' if mode=='unavailable' else 'succeeded')
    again=post(agent,'插问一下NUS在哪里',revision=first['preference_revision'],message_id='place-question')
    assert again.json()['replayed'] and calls==['NATIONAL UNIVERSITY OF SINGAPORE']
