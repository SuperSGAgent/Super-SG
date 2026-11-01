"""A current measured no-fit terminal preserves pending candidates and facts."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_progressive_recommendations import _listing
from test_rental_constraint_fidelity import preference

from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.search import ListingSearchRequest
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowToolRun, UserTask
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services.conversation_tools import ConversationTools


def test_posttool_current_over_limit_gap_does_not_spend_author_or_exclude_unmeasured_candidate(agent, monkeypatch):  # noqa: F811
    original_resolver = rental_chat.resolve_agent_release_plan
    def resolver(*args, **kwargs):
        selected = original_resolver(*args, **kwargs)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            'conversation_route_tool_enabled':True, 'conversation_review_mode':'on_rejection',
            'max_tool_calls_per_turn':2}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolver)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state=PreferenceState(values=(
            preference('destination.school','NUS'),preference('budget.max_monthly_sgd',1500),
            preference('household.occupants',1),preference('commute.max_minutes',30))).model_dump(mode='json')
    text='普通房单人1300/月，男女不限，无屋主同住。家具齐全。'
    rows=tuple(_listing(eligibility='needs_confirmation',rent=1300).model_copy(update={
        'title':title,'description':text,'advisor_evidence':inspect_candidate(
            title=title,description=text,listing_type='room',metadata={})}) for title in ('Alpha House','Beta House'))
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        if isinstance(call,SearchHomes):
            from api.services.search import _projection_metadata
            self.search_request=ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality=SimpleNamespace(reference_address='fixture-only NUS reference')
            self.search_result=inventory(*rows).model_copy(update={'projection':_projection_metadata(kwargs['session'])})
            self.search_identity=state_identity(self.state)
            self.observed_listing_ids.update(row.listing_id for row in rows)
            return {'status':'succeeded','listings':[self.card(row)for row in rows],
                'catalog_revision':self.search_result.projection.catalog_revision}
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    attempted=[]
    def check(*args,**kwargs):
        attempted.append(kwargs['listing_id'])
        return {'status':'succeeded','measured_reference_route':True,'verified_route':False,
            'reference_goal_comparison':'over_reference_goal','reference_minutes':64,
            'route':{'mode':'transit','travel_at':(datetime.now(UTC)+timedelta(days=1)).isoformat(),
                'comparison':{'mean_minutes':64},
                'expires_at':(datetime.now(UTC)+timedelta(minutes=5)).isoformat(),
                'itineraries':[{'total_seconds':3840,'walking_seconds':0,'transfers':0,'legs':[]}]},
            'binding':{'task_id':str(agent.task),'listing_id':str(rows[0].listing_id),
                'observation_id':str(rows[0].observation_id),'catalog_revision':kwargs['catalog_fence']}}
    monkeypatch.setattr(conversation_commutes,'check_candidate_commute',check)
    bad_draft={'action':'answer','intent':'advise','reply':'Alpha House每月1200，适合你。'}
    agent.actions.extend([{'action':'tools','calls':[{'tool':'listings.search'},
        {'tool':'commute.compare','listing_ids':[str(rows[0].listing_id)]}]},bad_draft])
    response=post(agent,'请按已保存的通勤硬上限比较这套，其他候选以后再看')
    assert response.status_code==200,response.text
    body=response.json()
    assert attempted==[rows[0].listing_id]
    assert body['conversation_agent']['model_calls']==1 and agent.actions==[bad_draft], body['conversation_agent']
    assert body['conversation_agent']['final_answer_valid']
    assert '通勤硬上限' in body['reply'] and '未测' in body['reply']
    assert '不是全市场无房' in body['reply'] and '路线服务' not in body['reply']
    assert not body['recommendation']['advisor']['candidate_ids']
    with agent.factory()as session:
        receipt=session.scalar(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id==body['workflow_run_id'],RentalWorkflowToolRun.tool_name=='commute.compare'))
        plan=receipt.result['rental_progressive_plan']
        assert plan['excluded_ids']==[str(rows[0].listing_id)]
        assert plan['eligible_ids']==[str(rows[1].listing_id)]
        assert receipt.result['route_observations'][0]['measured_reference_route'] is True
        assert receipt.result['route_observations'][0]['reference_minutes']==64
        event=session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],RentalWorkflowEvent.event_type=='agent.rental_scope_gap_completed'))
        assert event and event.payload['matching_completed'] is False
        assert event.payload['reason']=='scoped_hard_constraint_gap'


def test_actual_soft_window_delta_is_saved_and_other_requirements_are_unchanged(agent, monkeypatch):  # noqa: F811
    import json
    from pathlib import Path

    from test_conversation_agent_postgres import repair_only_review
    from test_rental_intake_protocol_postgres import install_read_only_fakes
    gold=json.loads((Path(__file__).parent/'fixtures/rental_modal_scope_gold.json').read_text())
    repair_only_review(monkeypatch)
    install_read_only_fakes(monkeypatch)
    prior=PreferenceState(values=(preference('destination.school','NUS的UTown'),
        preference('budget.max_monthly_sgd',1486),preference('household.occupants',1)))
    with agent.factory.begin()as session:
        session.get(UserTask,agent.task).preference_state=prior.model_dump(mode='json')
    agent.actions.extend([{'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'amenities','v':'有窗','s':'soft','q':'有窗更好但不是必须'}]},
        {'tool':'listings.search'}]}, {'action':'answer','reply':'新的房源线索仍待核实，不把未知信息当作匹配。'}])
    response=post(agent,gold['soft_window_message'])
    assert response.status_code==200,response.text
    body=response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert 'explicit_strength_mismatch' not in body['conversation_agent']['errors']
    assert 'RENTAL.REQUIREMENT_UPDATE_NOT_APPLIED' not in body['conversation_agent']['errors']
    values={value['field']:value for value in body['preference_state']['values']}
    assert values['amenities']['value']=='有窗' and values['amenities']['strength']=='soft'
    assert values['amenities']['evidence_text']=='有窗更好但不是必须'
    for original in prior.values:
        saved=values[original.field.value]
        assert saved['value']==original.value and saved['strength']==original.strength
    with agent.factory()as session:
        assert session.get(UserTask,agent.task).preference_state==body['preference_state']


def test_scoped_gap_does_not_skip_second_queued_comparison_with_one_tool_remaining(agent, monkeypatch):  # noqa: F811
    original_resolver = rental_chat.resolve_agent_release_plan
    def resolver(*args, **kwargs):
        selected = original_resolver(*args, **kwargs)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            'conversation_route_tool_enabled':True, 'conversation_review_mode':'on_rejection',
            'max_tool_calls_per_turn':3}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolver)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state=PreferenceState(values=(
            preference('destination.school','NUS'),preference('budget.max_monthly_sgd',1500),
            preference('household.occupants',1),preference('commute.max_minutes',30))).model_dump(mode='json')
    text='普通房单人1300/月，男女不限，无屋主同住。家具齐全。'
    rows=tuple(_listing(eligibility='needs_confirmation',rent=1300).model_copy(update={
        'title':title,'description':text,'advisor_evidence':inspect_candidate(
            title=title,description=text,listing_type='room',metadata={})}) for title in ('Alpha House','Beta House'))
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        if isinstance(call,SearchHomes):
            from api.services.search import _projection_metadata
            self.search_request=ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality=SimpleNamespace(reference_address='fixture-only NUS reference')
            self.search_result=inventory(*rows).model_copy(update={'projection':_projection_metadata(kwargs['session'])})
            self.search_identity=state_identity(self.state)
            self.observed_listing_ids.update(row.listing_id for row in rows)
            return {'status':'succeeded','listings':[self.card(row)for row in rows],
                'catalog_revision':self.search_result.projection.catalog_revision}
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    attempted=[]
    def check(*args,**kwargs):
        attempted.append(kwargs['listing_id'])
        row=next(row for row in rows if row.listing_id==kwargs['listing_id'])
        minutes=64 if row is rows[0] else 20
        return {'status':'succeeded','measured_reference_route':True,'verified_route':False,
            'reference_goal_comparison':'over_reference_goal' if minutes>30 else 'within_reference_goal','reference_minutes':minutes,
            'route':{'mode':'transit','travel_at':(datetime.now(UTC)+timedelta(days=1)).isoformat(),
                'comparison':{'mean_minutes':minutes},
                'expires_at':(datetime.now(UTC)+timedelta(minutes=5)).isoformat(),
                'itineraries':[{'total_seconds':minutes*60,'walking_seconds':0,'transfers':0,'legs':[]}]},
            'binding':{'task_id':str(agent.task),'listing_id':str(row.listing_id),
                'observation_id':str(row.observation_id),'catalog_revision':kwargs['catalog_fence']}}
    monkeypatch.setattr(conversation_commutes,'check_candidate_commute',check)
    bad_draft={'action':'answer','intent':'advise','reply':'Alpha House每月1200，适合你。'}
    agent.actions.extend([{'action':'tools','calls':[{'tool':'listings.search'},
        {'tool':'commute.compare','listing_ids':[str(rows[0].listing_id)]},
        {'tool':'commute.compare','listing_ids':[str(rows[1].listing_id)]}]},bad_draft])
    response=post(agent,'请分别核查这两套房源，按已保存的三十分钟硬上限比较')
    assert response.status_code==200,response.text
    body=response.json()
    assert attempted==[row.listing_id for row in rows], body
    assert body['conversation_agent']['final_answer_valid'],body
    with agent.factory()as session:
        receipts=session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id==body['workflow_run_id'],
            RentalWorkflowToolRun.tool_name=='commute.compare')).all()
        assert len(receipts)==2
        measured={str(child['listing']['listing_id']):child['reference_minutes']
            for receipt in receipts for child in receipt.result['route_observations']}
        assert measured=={str(rows[0].listing_id):64,str(rows[1].listing_id):20}
        premature=session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],
            RentalWorkflowEvent.event_type=='agent.rental_scope_gap_completed'))
        projections=session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],
            RentalWorkflowEvent.event_type=='agent.post_measurement_projection')).all()
        assert len(projections)==2
        # A later honest source gap may still be needed; it must not retire the
        # already-authorized second measurement before its projection exists.
        assert premature is None or premature.sequence>max(event.sequence for event in projections)


def test_per_origin_failure_does_not_skip_second_queued_comparison(agent, monkeypatch):  # noqa: F811
    original_resolver = rental_chat.resolve_agent_release_plan
    def resolver(*args, **kwargs):
        selected = original_resolver(*args, **kwargs)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            'conversation_route_tool_enabled':True, 'conversation_review_mode':'on_rejection',
            'max_tool_calls_per_turn':3}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolver)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state=PreferenceState(values=(
            preference('destination.school','NUS'),preference('budget.max_monthly_sgd',1500),
            preference('household.occupants',1),preference('commute.max_minutes',30))).model_dump(mode='json')
    text='普通房单人1300/月，男女不限，无屋主同住。家具齐全。'
    rows=tuple(_listing(eligibility='needs_confirmation',rent=1300).model_copy(update={
        'title':title,'description':text,'advisor_evidence':inspect_candidate(
            title=title,description=text,listing_type='room',metadata={})}) for title in ('Alpha House','Beta House'))
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        if isinstance(call,SearchHomes):
            from api.services.search import _projection_metadata
            self.search_request=ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality=SimpleNamespace(reference_address='fixture-only NUS reference')
            self.search_result=inventory(*rows).model_copy(update={'projection':_projection_metadata(kwargs['session'])})
            self.search_identity=state_identity(self.state)
            self.observed_listing_ids.update(row.listing_id for row in rows)
            return {'status':'succeeded','listings':[self.card(row)for row in rows],
                'catalog_revision':self.search_result.projection.catalog_revision}
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    attempted=[]
    def check(*args,**kwargs):
        attempted.append(kwargs['listing_id'])
        row=next(row for row in rows if row.listing_id==kwargs['listing_id'])
        minutes=64 if row is rows[0] else 20
        if row is rows[0]:
            return {'status':'failed','code':'ROUTE.PROVIDER_UNAVAILABLE',
                'binding':{'task_id':str(agent.task),'listing_id':str(row.listing_id),
                    'observation_id':str(row.observation_id),'catalog_revision':kwargs['catalog_fence']}}
        return {'status':'succeeded','measured_reference_route':True,'verified_route':False,
            'reference_goal_comparison':'over_reference_goal' if minutes>30 else 'within_reference_goal','reference_minutes':minutes,
            'route':{'mode':'transit','travel_at':(datetime.now(UTC)+timedelta(days=1)).isoformat(),
                'comparison':{'mean_minutes':minutes},
                'expires_at':(datetime.now(UTC)+timedelta(minutes=5)).isoformat(),
                'itineraries':[{'total_seconds':minutes*60,'walking_seconds':0,'transfers':0,'legs':[]}]},
            'binding':{'task_id':str(agent.task),'listing_id':str(row.listing_id),
                'observation_id':str(row.observation_id),'catalog_revision':kwargs['catalog_fence']}}
    monkeypatch.setattr(conversation_commutes,'check_candidate_commute',check)
    bad_draft={'action':'answer','intent':'advise','reply':'Alpha House每月1200，适合你。'}
    agent.actions.extend([{'action':'tools','calls':[{'tool':'listings.search'},
        {'tool':'commute.compare','listing_ids':[str(rows[0].listing_id)]},
        {'tool':'commute.compare','listing_ids':[str(rows[1].listing_id)]}]},bad_draft])
    response=post(agent,'请分别核查这两套房源，按已保存的三十分钟硬上限比较')
    assert response.status_code==200,response.text
    body=response.json()
    assert attempted==[row.listing_id for row in rows], body
    assert body['conversation_agent']['final_answer_valid'],body
    with agent.factory()as session:
        receipts=session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id==body['workflow_run_id'],
            RentalWorkflowToolRun.tool_name=='commute.compare')).all()
        assert len(receipts)==2
        measured={str(child['listing']['listing_id']):child['reference_minutes']
            for receipt in receipts for child in receipt.result['route_observations']
            if child.get('measured_reference_route')}
        assert measured=={str(rows[1].listing_id):20}
        premature=session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],
            RentalWorkflowEvent.event_type.in_(['agent.rental_scope_gap_completed','agent.route_failure_completed'])))
        projections=session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==body['workflow_run_id'],
            RentalWorkflowEvent.event_type=='agent.post_measurement_projection')).all()
        assert len(projections)==2
        # A later honest source gap may still be needed; it must not retire the
        # already-authorized second measurement before its projection exists.
        assert premature is None or premature.sequence>max(event.sequence for event in projections)
