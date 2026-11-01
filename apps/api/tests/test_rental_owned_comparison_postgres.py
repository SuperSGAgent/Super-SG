"""Actual owned-source comparison uses current receipts, never route reuse."""
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_progressive_recommendations import _listing
from test_rental_constraint_fidelity import preference

from api.domain.conversation_agent import ReadHome, SearchHomes
from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import inspect_candidate
from api.persistence.models import RentalWorkflowEvent, UserTask
from api.services import conversation_tools
from api.services.conversation_tools import ConversationTools

GOLD=json.loads((Path(__file__).parent/'fixtures/rental_owned_comparison_gold.json').read_text())


def setup_displayed(agent,monkeypatch,*,rows_gold=None,rents=(1300,980)):  # noqa: F811
    repair_only_review(monkeypatch)
    with agent.factory.begin()as session:
        session.get(UserTask,agent.task).preference_state=PreferenceState(values=(
            preference('destination.school','NUS的UTown'),preference('budget.max_monthly_sgd',1477),
            preference('household.occupants',1))).model_dump(mode='json')
    rows=[]
    for raw,amount in zip(rows_gold or GOLD['rows'],rents,strict=True):
        rows.append(_listing(eligibility='needs_confirmation',rent=amount).model_copy(update={**raw,
            'advisor_evidence':inspect_candidate(title=raw['title'],description=raw['description'],
                listing_type='room',metadata={})}))
    def search(session,request,**kwargs):
        from api.services.search import _projection_metadata
        subset=kwargs.get('only_listing_ids')
        return inventory(*(r for r in rows if not subset or r.listing_id in subset)).model_copy(update={
            'projection':_projection_metadata(session)})
    monkeypatch.setattr(conversation_tools,'search_listings',search)
    agent.actions.extend([{'action':'tools','calls':[{'tool':'listings.search'}]},
        {'action':'answer','intent':'preview','reply':'只展示广告原文，不当成适合推荐。',
            'listing_ids':[str(r.listing_id)for r in rows],'citations':['source-1']}])
    first=post(agent,'先看看已有广告原文例子，不当作适合我的推荐。')
    assert first.status_code==200,first.text
    assert first.json()['conversation_agent']['final_answer_valid'],first.text
    return rows,first.json()


def test_actual_two_sources_soft_window_compare_without_search_routes_or_author_retry(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch)
    captured=[]
    from api.services import rental_owned_comparison
    actual_comparison=rental_owned_comparison.owned_source_comparison
    def capture(tools):
        answer=actual_comparison(tools)
        if answer is not None:
            captured.append(tools)
        return answer
    monkeypatch.setattr(rental_owned_comparison,'owned_source_comparison',capture)
    executed=[]
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        executed.append(call)
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    agent.actions.append({'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'amenities','v':'有窗','s':'soft','q':'有窗更好但不是必须'}]},
        *[{'tool':'listings.detail','listing_id':str(row.listing_id)}for row in rows]]})
    response=post(agent,GOLD['message'],revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1
    assert len(executed)==3 and all(isinstance(call,ReadHome)for call in executed[1:])
    assert not any(isinstance(call,SearchHomes)for call in executed)
    assert not body['advisor']['candidate_ids'] and not body['conversation_agent']['selected_commute_coverage']
    assert all(row.title in body['reply']for row in rows)
    assert '1,300' in body['reply'] and '980' in body['reply']
    assert '不等于没有' in body['reply'] and '窗' in body['reply'] and '重算路线' in body['reply']
    assert not any(token in body['reply']for token in ('分钟','约17','约22'))
    with agent.factory()as session:
        event=session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],
            RentalWorkflowEvent.event_type=='agent.owned_source_comparison_completed'))
        assert event and event.payload['matching_completed']is False

    # Current captured endpoint tools, not a synthetic matching oracle.
    from copy import deepcopy
    from uuid import uuid4

    import pytest

    from api.services.conversation_agent import validate_answer
    from api.services.rental_owned_comparison import is_canonical_owned_comparison

    base=deepcopy(captured[-1])
    canonical=actual_comparison(base)
    assert canonical is not None and is_canonical_owned_comparison(canonical,base)
    for mutation in ('foreign','observation','inactive','old_catalog','unknown_id','reset','partial_read','expired_route'):
        tools=deepcopy(base)
        first_handle=next(handle for handle,source in tools.sources.items()if source.get('tool')=='listings.detail')
        if mutation=='foreign':
            tools.observations[first_handle]['binding']={'task_id':str(uuid4())}
        elif mutation=='observation':
            tools.observations[first_handle]['listing']['observation_id']=str(uuid4())
        elif mutation=='inactive':
            current=list(tools.search_result.listings)
            current[0]=current[0].model_copy(update={'is_active':False})
            tools.search_result=tools.search_result.model_copy(update={'listings':tuple(current)})
        elif mutation=='old_catalog':
            tools.observations[first_handle]['catalog_revision']='obsolete'
        elif mutation=='unknown_id':
            tools.baseline_listing_ids=(uuid4(),*tools.baseline_listing_ids[1:])
        elif mutation=='reset':
            tools.context_reset=True
        elif mutation=='partial_read':
            del tools.observations[first_handle]
        elif mutation=='expired_route':
            tools.observations['old-route']={'tool':'commute.check','measured_reference_route':True,
                'route':{'expires_at':'2001-01-01T00:00:00+00:00','comparison':{'mean_minutes':1}}}
        assert actual_comparison(tools)is None,mutation
    forged=canonical.model_copy(update={'reply':canonical.reply.replace('1,300','1,400')})
    assert not is_canonical_owned_comparison(forged,base)
    with pytest.raises(ValueError,match='MONTHLY_PRICE|UNBOUND_SOURCE_CLAIM'):
        validate_answer(forged,base)


def test_wrong_new_search_route_and_unknown_detail_are_denied_before_execution(agent,monkeypatch):  # noqa: F811
    from uuid import uuid4

    rows,first=setup_displayed(agent,monkeypatch)
    executed=[]
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        executed.append(call)
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    agent.actions.extend([{'action':'tools','calls':[
        {'tool':'listings.search'},
        {'tool':'commute.compare','listing_ids':[str(r.listing_id)for r in rows]},
        {'tool':'listings.detail','listing_id':str(uuid4())}]},
        {'action':'tools','calls':[{'tool':'listings.detail','listing_id':str(row.listing_id)}for row in rows]}])
    response=post(agent,'独立卫生间更好但不是必须，只比较刚才已经看过的选择，不找新的，也不重新查路线。',
        revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert len(executed)==2 and all(isinstance(call,ReadHome)for call in executed)
    assert {call.listing_id for call in executed}=={row.listing_id for row in rows}
    assert body['conversation_agent']['tool_calls']==2
    assert not body['advisor']['candidate_ids']
    with agent.factory()as session:
        events=session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],
            RentalWorkflowEvent.event_type=='agent.owned_comparison_scope_enforced')).all()
        assert len(events)==3 and all(e.payload['tool_executed']is False for e in events)


def test_current_900_budget_conflicts_still_finish_exact_two_source_fact_comparison(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch)
    agent.actions.append({'action':'tools','calls':[
        {'tool':'preferences.propose','operations':[{'f':'budget.max_monthly_sgd','v':900,'s':'hard','q':'预算上限改为900'}]},
        *[{'tool':'listings.detail','listing_id':str(row.listing_id)}for row in rows]]})
    response=post(agent,'预算上限改为900，只比较刚才的两套，不找新房，不重新算通勤。',
        revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==3
    assert not body['advisor']['candidate_ids']
    assert all(row.title in body['reply']for row in rows)
    assert body['reply'].count('不符合你当前的预算上限，不建议选它')==2
    assert all(term not in body['reply']for term in ('分钟','不生成推荐卡片','完整匹配','说“继续”'))
    assert next(v['value']for v in body['preference_state']['values']if v['field']=='budget.max_monthly_sgd')==900


def test_current_actual_male_role_keeps_source_facts_but_withholds_female_restricted_choice(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch)
    agent.actions.append({'action':'tools','calls':[
        {'tool':'listings.detail','listing_id':str(row.listing_id)}for row in rows]})
    response=post(agent,'更正，是帮弟弟找，实际一个男生入住。只比较刚才的两套，不找新房，不重新算通勤。',
        revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==2
    assert not body['advisor']['candidate_ids']
    assert all(row.title in body['reply']for row in rows)
    assert '入住性别要求' in body['reply'] and '不建议选它' in body['reply']
    assert '1,300' in body['reply'] and '分钟' not in body['reply']
    with agent.factory()as session:
        event=session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],
            RentalWorkflowEvent.event_type=='agent.owned_source_comparison_completed'))
        assert event and event.payload['matching_completed']is False and event.payload['recommendation_cards']is False


def test_pref_only_actual_smu_scope_autocompletes_both_owned_details_without_another_model(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch)
    agent.actions.append({'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'private_bathroom.required','v':True,'s':'soft','q':'独立卫生间更好但不是必须'}]}]})
    response=post(agent,'独立卫生间更好但不是必须，只比较刚才已经看过的选择，不找新的，也不重新查路线。',
        revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==3
    assert all(row.title in body['reply']for row in rows)and '1,300' in body['reply']and '980' in body['reply']
    assert not body['advisor']['candidate_ids']
    with agent.factory()as session:
        from api.persistence.models import RentalWorkflowToolRun
        names=session.scalars(select(RentalWorkflowToolRun.tool_name).where(
            RentalWorkflowToolRun.run_id==body['workflow_run_id'])).all()
        assert sorted(names)==['listings.detail','listings.detail','preferences.propose']
        assert not session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],RentalWorkflowEvent.event_type=='agent.followthrough_search'))


def test_plain_answer_autocompletes_only_current_owned_sources_without_author_retry(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch)
    agent.actions.append({'action':'answer','reply':'两套独卫未知，不能进一步比较。'})
    response=post(agent,'只比较刚才的两套，不找新房，不重新算通勤。',revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==2
    assert all(row.title in body['reply']for row in rows)and '1,300' in body['reply']
    assert not body['advisor']['candidate_ids']


def test_scheduled_and_successful_owned_reads_are_not_duplicated(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch)
    executed=[]
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        executed.append(call)
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    agent.actions.append({'action':'tools','calls':[
        {'tool':'listings.detail','listing_id':str(rows[0].listing_id)},
        {'tool':'listings.detail','listing_id':str(rows[0].listing_id)}]})
    response=post(agent,'只比较刚才的两套，不找新房，不重新算通勤。',revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==2
    assert [call.listing_id for call in executed]==[rows[0].listing_id,rows[1].listing_id]


def test_owned_failed_read_does_not_retry_or_skip_independent_pending_sibling(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch)
    attempted=[]
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        if isinstance(call,ReadHome):
            attempted.append(call.listing_id)
            if call.listing_id==rows[0].listing_id:
                raise ValueError('DETAIL.READ_FAILED')
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    agent.actions.append({'action':'tools','calls':[{'tool':'listings.detail','listing_id':str(rows[0].listing_id)}]})
    response=post(agent,'只比较刚才的两套，不找新房，不重新算通勤。',revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==2
    assert attempted==[rows[0].listing_id,rows[1].listing_id]
    assert rows[1].title in body['reply']and rows[0].title not in body['reply']
    assert '尚未完成' in body['reply']and '原文尚未核实' in body['reply']and '原文读取失败' in body['reply']
    assert not body['advisor']['candidate_ids']


def test_explicit_paused_source_comparison_reads_only_owned_group_and_keeps_pause(agent,monkeypatch):  # noqa: F811
    rows,first=setup_displayed(agent,monkeypatch)
    agent.actions.append({'action':'answer','reply':'找房已暂停。'})
    paused=post(agent,'暂停找房。',revision=first['preference_revision'])
    assert paused.status_code==200,paused.text
    agent.actions.append({'action':'answer','reply':'我会保持暂停。'})
    response=post(agent,'保持暂停，只比较刚才的两套，不找新房，不重新算通勤。',
        revision=paused.json()['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==2
    assert all(row.title in body['reply']for row in rows) and not body['advisor']['candidate_ids']
    with agent.factory()as session:
        modes=session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],RentalWorkflowEvent.event_type=='assistance.search_mode')).all()
        assert modes and all(event.payload['paused']is True for event in modes)


def test_one_original_tool_slot_only_saves_edit_and_truthfully_has_no_source_comparison(agent,monkeypatch):  # noqa: F811
    from dataclasses import replace

    from api.routes import rental_chat
    _,first=setup_displayed(agent,monkeypatch)
    original=rental_chat.resolve_agent_release_plan
    def resolve(*args,**kwargs):
        plan=original(*args,**kwargs)
        return replace(plan,served=replace(plan.served,policy={**plan.served.policy,'max_tool_calls_per_turn':1}))
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',resolve)
    agent.actions.append({'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'amenities','v':'有窗','s':'soft','q':'有窗更好但不是必须'}]}]})
    response=post(agent,GOLD['message'],revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==1
    assert '这轮还没读成' in body['reply'] and '尚未完成' in body['reply']
    assert '1,300' not in body['reply']and '980' not in body['reply']and not body['advisor']['candidate_ids']
    with agent.factory()as session:
        event=session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],
            RentalWorkflowEvent.event_type=='agent.owned_source_comparison_completed'))
        assert event and event.payload['requested_comparison_complete']is False
        assert event.payload['read_listing_ids']==[] and event.payload['matching_completed']is False


def test_two_original_tool_slots_save_edit_and_only_one_actual_source_partial(agent,monkeypatch):  # noqa: F811
    from dataclasses import replace

    from api.routes import rental_chat
    rows,first=setup_displayed(agent,monkeypatch)
    original=rental_chat.resolve_agent_release_plan
    def resolve(*args,**kwargs):
        plan=original(*args,**kwargs)
        return replace(plan,served=replace(plan.served,policy={**plan.served.policy,'max_tool_calls_per_turn':2}))
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',resolve)
    agent.actions.append({'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'amenities','v':'有窗','s':'soft','q':'有窗更好但不是必须'}]}]})
    response=post(agent,GOLD['message'],revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==2
    assert sum(row.title in body['reply']for row in rows)==1 and '尚未完成' in body['reply']
    assert not body['advisor']['candidate_ids']


def test_pending_party_does_not_erase_owned_source_facts_or_claim_applicable_total(agent,monkeypatch):  # noqa: F811
    from api.domain.preferences import PreferenceClarification

    rows,first=setup_displayed(agent,monkeypatch)
    with agent.factory.begin()as session:
        task=session.get(UserTask,agent.task)
        state=PreferenceState.model_validate(task.preference_state)
        task.preference_state=state.model_copy(update={'pending_clarifications':(PreferenceClarification(
            field='household.occupants',reason='actual party not decided',source_message_id='owned-pending',
            evidence_text='还没确定一个人还是两个人住'),)}).model_dump(mode='json')
    agent.actions.append({'action':'answer','reply':'还不知道人数，不能看原文。'})
    response=post(agent,'只比较刚才的两套，不找新房，不重新算通勤。',revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['tool_calls']==2 and body['conversation_agent']['model_calls']==1
    assert all(row.title in body['reply']for row in rows)
    assert '不能当作你适用的总月租' in body['reply']and not body['advisor']['candidate_ids']
    assert body['preference_state']['pending_clarifications']


def test_rejected_pref_in_owned_comparison_is_not_hidden_by_auto_factual_completion(agent,monkeypatch):  # noqa: F811
    _,first=setup_displayed(agent,monkeypatch)
    attempted=[]
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        attempted.append(call)
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    agent.actions.extend([{'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'budget.max_monthly_sgd','v':900,'s':'hard','q':'预算900'}]}]},
        {'action':'answer','reply':'已经保存并比较好了。'}])
    response=post(agent,GOLD['message'],revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert not body['conversation_agent']['final_answer_valid'],body
    assert 'RENTAL.REQUIREMENT_UPDATE_NOT_APPLIED' in body['conversation_agent']['errors']
    assert not any(isinstance(call,ReadHome)for call in attempted)
    assert not body['advisor']['candidate_ids']
    assert next(v['value']for v in body['preference_state']['values']if v['field']=='budget.max_monthly_sgd')==1477


def test_native_pref_only_owned_comparison_uses_original_call_and_synthetic_owned_reads(agent,monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from api.config import settings
    from api.llm.contracts import GenerationResult, GenerationUsage
    from api.llm.releases import environment_release
    from api.routes import rental_chat
    rows,first=setup_displayed(agent,monkeypatch)
    endpoint=environment_release().primary
    monkeypatch.setattr(settings,'RENTAL_AGENT_NATIVE_TOOLS_ENABLED',True)
    monkeypatch.setattr(settings,'RENTAL_AGENT_NATIVE_QUALIFIED_ENDPOINTS',endpoint.base_url.rstrip('/')+'#'+endpoint.model)
    generated=[]
    original=rental_chat.AgentRuntime
    class Native(original):
        def generate_tools(self,**kwargs):
            generated.append(kwargs)
            assert len(generated)==1,'No extra author pass permitted after current source receipts'
            message={'role':'assistant','content':None,'tool_calls':[{'id':'owned-pref-call','type':'function',
                'function':{'name':'update_requirements','arguments':json.dumps({'amenities_preference':'有窗',
                    'soft_fields':['amenities_preference'],'evidence_clauses':{'amenities_preference':0}})}}]}
            return SimpleNamespace(generation=GenerationResult(content=json.dumps(message),model='mock-native',
                usage=GenerationUsage(total_tokens=100)),fallback_used=False)
    monkeypatch.setattr(rental_chat,'AgentRuntime',Native)
    response=post(agent,GOLD['message'],revision=first['preference_revision'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid'],body
    assert body['conversation_agent']['model_calls']==1 and body['conversation_agent']['tool_calls']==3
    assert all(row.title in body['reply']for row in rows)and not body['advisor']['candidate_ids']


def test_pause_without_explicit_source_comparison_never_reads_sources(agent,monkeypatch):  # noqa: F811
    _,first=setup_displayed(agent,monkeypatch)
    attempted=[]
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        attempted.append(call)
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    agent.actions.append({'action':'answer','reply':'找房已暂停。'})
    response=post(agent,'暂停找房，不要再做比较。',revision=first['preference_revision'])
    assert response.status_code==200,response.text
    assert response.json()['conversation_agent']['final_answer_valid']
    assert response.json()['conversation_agent']['tool_calls']==0 and not attempted


@pytest.mark.parametrize('message', [
    '保持暂停，只比较刚才的两套房间条件和报价，不找新房，不重新算通勤。',
    '保持暂停，只比较刚才的两套，不找新房，不重新算通勤。',
    '先暂停，就刚才两套的独卫情况和房间条件对比一下，原文没有写就逐套说未知，不要查其他房源或重算路线。',
    '保持暂停，只比较刚才的两套房间条件和报价',
])
def test_actual_aspect_reference_comparison_reads_exact_disclosed_pair_and_replay(agent, monkeypatch, message):  # noqa: F811
    from uuid import uuid4

    from api.domain.conversation_agent import CompareCommutes
    from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
    rows, producer = setup_displayed(agent, monkeypatch)
    attempted = []
    execute = ConversationTools.execute
    def capture(self, call, **kwargs):
        attempted.append(call)
        return execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', capture)
    agent.actions.append({'action': 'answer', 'reply': '保持暂停。'})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=producer['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    shown_cards = [card for group in ('confirmed_matches', 'alternatives', 'preview', 'needs_confirmation')
        for card in producer['recommendation'].get(group, [])]
    expected = list(dict.fromkeys(card['listing']['listing_id'] for card in shown_cards))
    assert set(expected) == {str(row.listing_id) for row in rows}
    assert [str(call.listing_id) for call in attempted if isinstance(call, ReadHome)] == expected
    assert len(attempted) == 2 and not any(isinstance(call, (SearchHomes, CompareCommutes)) for call in attempted)
    assert not body['advisor']['candidate_ids'] and all(row.title in body['reply'] for row in rows)
    assert body['conversation_agent']['tool_calls'] == 2
    with agent.factory() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.owned_source_comparison_completed'))
        assert event and event.payload['listing_ids'] == expected
        assert event.payload['read_listing_ids'] == expected and event.payload['requested_comparison_complete']
        assert event.payload['search_remains_paused'] and not event.payload['historical_numeric_routes_reused']
        actual = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [tool.tool_name for tool in actual] == ['listings.detail', 'listings.detail']
        turn = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task,
            RentalPreferenceTurn.client_message_id == mid))
        assert turn.user_message == message and turn.assistant_reply == body['reply']
    calls = len(agent.calls)
    replay = post(agent, message, message_id=mid, revision=producer['preference_revision'])
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == calls and len(attempted) == 2
    _aspect_proof(message, {'producer': producer, 'consumer': body, 'expected_ids': expected,
        'event': event.payload, 'replay': replay.json()})


@pytest.mark.parametrize('mode', ['missing', 'extra', 'timeout'])
def test_actual_unresolved_aspect_scope_clarifies_without_hidden_reads_even_after_final_timeout(agent, monkeypatch, mode):  # noqa: F811
    from uuid import uuid4

    from api.llm.contracts import LLMErrorCode, LLMRuntimeError
    from api.persistence.models import RentalWorkflowToolRun
    from api.routes import rental_chat
    final_failures = []
    revision = 0
    if mode == 'extra':
        _, prior = setup_displayed(agent, monkeypatch)
        revision = prior['preference_revision']
        message = '保持暂停，只对比刚才两套的房间条件和报价，再把另外那套也一起放进来；不找新房也不算路线。'
    else:
        message = '保持暂停，只比较刚才两套的房间条件和报价。'
    attempted = []
    execute = ConversationTools.execute
    def capture(self, call, **kwargs):
        attempted.append(call)
        return execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', capture)
    if mode == 'timeout':
        runtime = rental_chat.AgentRuntime
        class TimeoutFinalAuthor(runtime):
            def generate_structured(self, **kwargs):
                if kwargs.get('prompt_role') == 'rental_answer_review' or kwargs.get('schema_name') == 'rental_agent_answer_review':
                    final_failures.append({'schema': kwargs.get('schema_name'), 'prompt_role': kwargs.get('prompt_role')})
                    raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
                self_action = {'action': 'tools', 'calls': [{'tool': 'listings.search'}]}
                agent.actions.insert(0, self_action)
                return super().generate_structured(**kwargs)
        monkeypatch.setattr(rental_chat, 'AgentRuntime', TimeoutFinalAuthor)
    else:
        agent.actions.append({'action': 'answer', 'reply': '保持暂停。'})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert '尚未确定' in body['reply'] and '名称或序号' in body['reply']
    assert '不会加入未展示来源' in body['reply'] and not body['advisor']['candidate_ids']
    assert not attempted
    if mode == 'timeout':
        assert final_failures and 'LLM.TIMEOUT' in body['conversation_agent']['errors']
    with agent.factory() as session:
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert not tools
        clarification = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.owned_source_scope_clarified'))
        if mode == 'timeout':
            assert clarification and clarification.payload['after_author_failure']
            assert clarification.payload['source_scope_resolved'] is False
            assert clarification.payload['source_read_completed'] is False
            assert clarification.payload['matching_completed'] is False
    calls = len(agent.calls)
    replay = post(agent, message, message_id=mid, revision=revision)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == calls and not attempted
    _aspect_proof(mode, {'message': message, 'consumer': body, 'replay': replay.json(), 'actual_tools': [], 'final_author_failures': final_failures,
        'clarification_event': clarification.payload if clarification else None})


def _aspect_proof(label, value):
    import hashlib
    import os
    if prefix := os.getenv('EXISTING_COMPARISON_ASPECT_PROOF_PATH'):
        suffix = hashlib.sha256(label.encode()).hexdigest()[:12]
        file = Path(prefix + '-' + suffix + '.private.json'); assert not file.exists()
        file.write_text(json.dumps(value, ensure_ascii=False, indent=2)); file.chmod(0o600)
