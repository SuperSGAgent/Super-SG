"""Two-turn ordinary-model contract; typed changes replace extraction repair."""
import pytest
from rental_chat_test_support import postgres_engine as postgres_engine  # noqa: PLC0414
from sqlalchemy import select
from test_conversation_agent_postgres import agent as agent  # noqa: PLC0414
from test_conversation_agent_postgres import post

from api.persistence.models import RentalPreferenceTurn


@pytest.mark.parametrize('budget_field,strength',[
    ('budget.max_monthly_sgd','hard'),('budget.target_monthly_sgd','soft')])
def test_school_then_budget_and_commute_remain_atomic_replayable(agent,budget_field,strength):
    agent.actions.extend([
        {'action':'tools','calls':[{'tool':'preferences.propose','operations':[
            {'f':'destination.school','v':'NUS','s':'hard','q':'NUS'}]}]},
        {'action':'answer','reply':'已保留学校背景。你希望怎样的住处？'}])
    first=post(agent,'我想在NUS附近找房',message_id='school')
    assert first.status_code==200,first.text
    one=first.json();assert one['conversation_agent']['final_answer_valid']
    quote='预算最多1500' if strength=='hard' else '理想租金1500左右'
    message=quote+'，最好通勤30分钟，租一个房间，租期一年'
    agent.actions.extend([
        {'action':'tools','calls':[{'tool':'preferences.propose','operations':[
            {'f':budget_field,'v':1500,'s':strength,'q':quote},
            {'f':'commute.max_minutes','v':30,'s':'soft','q':'最好通勤30分钟'},
            {'f':'rental_mode','v':'shared','s':'hard','q':'租一个房间'},
            {'f':'lease.term','v':'一年','s':'hard','q':'租期一年'}]}]},
        {'action':'answer','reply':'要求已保留，实际通勤仍须查询核实。'}])
    r=post(agent,message,revision=one['preference_revision'],message_id='budget')
    assert r.status_code==200,r.text
    body=r.json();assert body['conversation_agent']['final_answer_valid']
    values={v['field']:v for v in body['preference_state']['values']}
    assert values['destination.school']['value']=='NUS'
    assert values[budget_field]['value']==1500 and values[budget_field]['strength']==strength
    assert values['commute.max_minutes']['value']==30 and values['commute.max_minutes']['strength']=='soft'
    assert values['rental_mode']['value']=='shared' and values['lease.term']['value']=='一年'
    calls=len(agent.calls)
    replay=post(agent,message,revision=one['preference_revision'],message_id='budget')
    assert replay.json()['replayed'] and replay.json()['reply']==body['reply'] and len(agent.calls)==calls
    with agent.factory() as s:
        assert len(list(s.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id==agent.task))))==2
