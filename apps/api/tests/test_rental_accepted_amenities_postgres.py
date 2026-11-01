"""Actual staged/save/recovery/qualification and cancellation for existing amenities."""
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
from test_rental_automatic_portfolio_postgres import install_current_portfolio
from test_rental_owned_comparison_postgres import setup_displayed

from api.domain.preferences import PreferenceState
from api.domain.rental_decision import decision_evidence
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalWorkflowToolRun, UserTask
from api.routes import rental_chat


def author_runtime(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            agent.calls.append(kwargs)
            action = agent.actions.pop(0) if agent.actions else {'action':'answer','reply':'只讨论，不改变任何找房条件。'}
            if isinstance(action, Exception):
                raise action
            value = dict(action)
            if kwargs.get('schema_name') == 'rental_agent_answer_review':
                value.pop('action', None)
                value.pop('calls', None)
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(content=json.dumps(value, ensure_ascii=False), model='offline-amenity-author',
                    usage=GenerationUsage(input_tokens=100, output_tokens=100, total_tokens=200)), fallback_used=False)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)


@pytest.mark.parametrize('forced_timeout,unknown', [(False,False), (True,False), (False,True)])
def test_actual_hard_amenity_saved_and_qualified_on_normal_and_recovery(agent, monkeypatch, forced_timeout, unknown):  # noqa: F811
    import test_rental_automatic_portfolio_postgres as portfolio
    base = portfolio.portfolio_fixture
    def fixture():
        tools, rows = base()
        descriptions = ('冷气情况未写。',)*3 if unknown else ('房间有空调。', '房间没有冷气。', '普通房，冷气情况未写。')
        updated = tuple(row.model_copy(update={'description': row.description+description}) for row,description in zip(rows,descriptions,strict=True))
        tools.search_result = tools.search_result.model_copy(update={'listings':updated})
        return tools, updated
    monkeypatch.setattr(portfolio, 'portfolio_fixture', fixture)
    author_runtime(agent, monkeypatch)
    rows, _calls, revision = install_current_portfolio(agent, monkeypatch)
    agent.actions.append({'action':'tools','calls':[{'tool':'preferences.propose','amenities_preference':'卧室必须有冷气',
        'evidence_clauses':{'amenities_preference':0}}, {'tool':'listings.search'}]})
    if forced_timeout:
        agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    else:
        agent.actions.append({'action':'answer','intent':'preview','reply':'比较适合的房间。',
            'listing_ids':[str(rows[0].listing_id)],'citations':['source-2']})
    message = '卧室必须有冷气，请按其他已经保存的条件比较房间和公共交通。'
    response = post(agent, message, message_id='hard-amenity-save', revision=revision)
    assert response.status_code == 200, response.text
    body = response.json()
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        state = PreferenceState.model_validate(task.preference_state)
        value = next(p for p in state.values if p.field == 'amenities')
        assert value.value == '卧室必须有冷气' and value.strength == 'hard'
        assert value.evidence_text == '卧室必须有冷气'
        decisions = [decision_evidence(row,state) for row in rows]
        outcomes = [next(c.outcome for c in d.conditions if c.topic == 'room_amenity') for d in decisions]
        assert outcomes == (['needs_source']*3 if unknown else ['pass','conflict','needs_source'])
        assert task.preference_state == body['preference_state']
    selected = body['advisor']['candidate_ids']
    assert set(selected) <= ({str(rows[0].listing_id)} if not unknown else set()), body
    if not unknown:
        assert selected == [str(rows[0].listing_id)], body
    if forced_timeout:
        assert 'LLM.TIMEOUT' in body['conversation_agent']['errors'], body
    count = len(agent.calls)
    replay = post(agent,message,message_id='hard-amenity-save',revision=revision)
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply'] and len(agent.calls) == count


@pytest.mark.parametrize('message', ['广告写着“卧室必须有冷气”，这不是我的要求。', '假如以后必须要有冷气，现在先讨论。'])
def test_actual_unowned_facility_proposal_never_commits_hard_requirement(agent, monkeypatch, message):  # noqa: F811
    author_runtime(agent,monkeypatch)
    call = {'tool':'preferences.propose','amenities_preference':'卧室必须有冷气','evidence_clauses':{'amenities_preference':0}}
    agent.actions.extend([{'action':'tools','calls':[call]},{'action':'answer','reply':'这只是讨论，不改找房条件。'}])
    response = post(agent,message,message_id='no-hard-facility')
    assert response.status_code == 200, response.text
    with agent.factory() as session:
        state = session.get(UserTask,agent.task).preference_state
        assert not any(p['field']=='amenities' for p in state.get('values',()))
    assert response.json()['conversation_agent']['errors'], response.text


def test_actual_removed_hard_amenity_not_applied_to_paused_old_source_comparison(agent,monkeypatch):  # noqa: F811
    rows,first = setup_displayed(agent,monkeypatch,rows_gold=[
        {'title':'有冷气普通房','description':'普通房1300/月，限一人，房间有冷气。'},
        {'title':'无冷气普通房','description':'普通房980/月，限一人，房间没有冷气。'}])
    with agent.factory.begin() as session:
        from api.domain.preferences import PreferenceValue
        task=session.get(UserTask,agent.task)
        state=PreferenceState.model_validate(task.preference_state)
        task.preference_state=state.model_copy(update={'values':(*state.values,PreferenceValue(field='amenities',
            value='卧室必须有冷气',strength='hard',source_message_id='accepted-earlier',evidence_text='卧室必须有冷气'))}).model_dump(mode='json')
    agent.actions.append({'action':'answer','reply':'找房已暂停。'})
    paused=post(agent,'暂停找房。',revision=first['preference_revision'])
    assert paused.status_code==200,paused.text
    agent.actions.append({'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'o':'remove','f':'amenities','q':'之前必须有冷气那条取消了'}]},
        *[{'tool':'listings.detail','listing_id':str(row.listing_id)} for row in rows]]})
    message='之前必须有冷气那条取消了。保持暂停，只比较刚才的两套，不找新房，不重新算通勤。'
    revision=paused.json()['preference_revision']
    response=post(agent,message,message_id='cancel-old-amenity',revision=revision)
    assert response.status_code==200,response.text
    body=response.json()
    with agent.factory() as session:
        from api.services.conversation_context import load_conversation_context
        state=PreferenceState.model_validate(session.get(UserTask,agent.task).preference_state)
        assert not any(p.field=='amenities' for p in state.values)
        assert load_conversation_context(session,user_id=USER_ID,task_id=agent.task).search_paused
        assert all(not any(c.topic=='room_amenity' for c in decision_evidence(row,state).conditions) for row in rows)
        runs=list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==body['workflow_run_id'])))
        assert [run.tool_name for run in runs]==['preferences.propose','listings.detail','listings.detail']
    assert not body['advisor']['candidate_ids'] and '没有空调' in body['reply']
    count=len(agent.calls)
    replay=post(agent,message,message_id='cancel-old-amenity',revision=revision)
    assert replay.json()['replayed'] and len(agent.calls)==count
