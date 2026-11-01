"""Actual captured decision points are served through ordinary endpoint guards."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_rental_decision_coverage import GOLD, gold_tools, mixed_pending_tools
from test_rental_owned_comparison_postgres import setup_displayed

from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.search import ListingSearchRequest
from api.persistence.models import RentalWorkflowEvent, UserTask
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services.conversation_tools import ConversationTools


def test_actual_round6_saved_private_bathroom_bonus_answers_both_unknowns_after_owned_details(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch,rows_gold=GOLD['private_bathroom']['rows'],rents=(1200,980))
    agent.actions.append({'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'private_bathroom.required','v':True,'s':'soft','q':'独立卫生间更好但不是必须'}]}]})
    response=post(agent,GOLD['private_bathroom']['message'],revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==3
    assert all(row.title in body['reply']for row in rows)
    assert '第1项的独立卫生间证据仍不足' in body['reply']
    assert '第2项的独立卫生间证据仍不足' in body['reply']
    assert '未配独立卫生间' not in body['reply'] and not body['advisor']['candidate_ids']
    saved=next(v for v in body['preference_state']['values']if v['field']=='private_bathroom.required')
    assert saved['value']is True and saved['strength']=='soft'


@pytest.mark.parametrize('source_pending_within_goal',[False,True])
def test_actual_round8_two_over_limit_measurements_and_party_prices_survive_one_failed_query(agent,monkeypatch,source_pending_within_goal):  # noqa: F811
    repair_only_review(monkeypatch)
    prior,rows=mixed_pending_tools()if source_pending_within_goal else gold_tools()
    original_plan=rental_chat.resolve_agent_release_plan
    def resolve(*args,**kwargs):
        plan=original_plan(*args,**kwargs)
        return replace(plan,served=replace(plan.served,policy={**plan.served.policy,
            'conversation_route_tool_enabled':True,'conversation_review_mode':'on_rejection'}))
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',resolve)
    with agent.factory.begin()as session:
        session.get(UserTask,agent.task).preference_state=prior.state.model_dump(mode='json')
    execute=ConversationTools.execute
    def current_search(self,call,**kwargs):
        if isinstance(call,SearchHomes):
            from api.services.search import _projection_metadata
            self.search_request=ListingSearchRequest(destination_anchors=('NTU南洋商学院',))
            self.search_locality=SimpleNamespace(reference_address='NTU business school reference')
            self.search_result=inventory(*rows).model_copy(update={'projection':_projection_metadata(kwargs['session'])})
            self.search_identity=state_identity(self.state)
            self.observed_listing_ids.update(row.listing_id for row in rows)
            return {'status':'succeeded','catalog_revision':self.search_result.projection.catalog_revision,
                'listings':[self.card(row,detail=True)for row in rows]}
        return execute(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',current_search)
    attempts=[]
    def measured(*args,**kwargs):
        key=kwargs['listing_id'];attempts.append(key)
        index=next(i for i,row in enumerate(rows)if row.listing_id==key)
        child=deepcopy(prior.observations[f'route-{index}'])
        child.pop('tool',None)
        child['binding'].update(task_id=str(agent.task),catalog_revision=kwargs['catalog_fence'])
        return child
    monkeypatch.setattr(conversation_commutes,'check_candidate_commute',measured)
    unused={'action':'answer','reply':'未校验的旧草稿不应再被请求。'}
    agent.actions.extend([{'action':'tools','calls':[{'tool':'listings.search'},
        {'tool':'commute.compare','listing_ids':[str(row.listing_id)for row in rows]}]},unused])
    response=post(agent,GOLD['hard_goal']['message'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert attempts==[row.listing_id for row in rows]
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==2
    assert agent.actions==[unused]
    assert '78分钟' in body['reply'] and '两人总月租S$1200' in body['reply']
    if source_pending_within_goal:
        assert '20分钟' in body['reply'] and '未超过通勤硬上限' in body['reply']
        assert '月租口径仍待核实' in body['reply'] and '不作为推荐' in body['reply']
        assert '这条通勤尚未完成当前核查' not in body['reply']
        assert '两人总月租S$1500' not in body['reply']
    else:
        assert '64分钟' in body['reply'] and '两人总月租S$1500' in body['reply']
    assert body['reply'].count('不建议选择')==(1 if source_pending_within_goal else 2)
    assert '查询失败' in body['reply']
    assert not body['advisor']['candidate_ids'] and len(body['conversation_agent']['citations'])>=2
    with agent.factory()as session:
        event=session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],RentalWorkflowEvent.event_type=='agent.route_failure_completed'))
        assert event and event.payload['matching_completed']is False
