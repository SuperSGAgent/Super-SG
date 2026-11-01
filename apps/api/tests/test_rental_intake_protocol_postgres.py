"""Actual leased intake success / rejected housing action never fake-complete."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)

from api.domain.conversation_agent import LookupPlace, SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.rental_need_changes import ConversationWireStep
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalWorkflowEvent, UserTask
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools

GOLD = json.loads((Path(__file__).parent/'fixtures/rental_intake_protocol_gold.json').read_text())


def failed_proposal():
    return LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        generation=GenerationResult(content=json.dumps(GOLD['rejected_proposals'][0], ensure_ascii=False),
            model='mock-intake', usage=GenerationUsage(input_tokens=100, output_tokens=100, total_tokens=200)),
        validation_issues=({'path':'pets','reason':'PETS_REQUIRES_CURRENT_USER_CHOICE'},))


def install_read_only_fakes(monkeypatch):
    original = ConversationTools.execute
    calls = []
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        if isinstance(call, LookupPlace):
            return {'status':'succeeded','resolution_status':'resolved_reference', 'query':call.query}
        if isinstance(call, SearchHomes):
            from api.services.rental_search import search_request_for_preferences
            from api.services.search import _projection_metadata
            self.search_request = search_request_for_preferences(self.state)
            self.search_locality = SimpleNamespace(reference_address='fixture-only NTU reference')
            self.search_result = inventory().model_copy(update={'projection':_projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            return {'status':'succeeded','listings':[], 'total':0,
                'catalog_revision':self.search_result.projection.catalog_revision}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    return calls


@pytest.mark.parametrize('dependent_lookup', [False, True])
def test_rejected_housing_update_then_generic_advice_is_unsaved_not_complete(agent, monkeypatch, dependent_lookup):  # noqa: F811
    repair_only_review(monkeypatch)
    calls = install_read_only_fakes(monkeypatch)
    agent.actions.append(failed_proposal())
    if dependent_lookup:
        agent.actions.append({'action':'tools','calls':[{'tool':'places.lookup','query':'NTU南洋商学院'}]})
    else:
        agent.actions.append(failed_proposal())
    agent.actions.append({'action':'answer','intent':'advise','reply':'需要核实双人总月租，目前没有报价或路线结果，不能比较。'})
    response = post(agent, GOLD['message'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert not body['conversation_agent']['final_answer_valid']
    assert 'RENTAL.REQUIREMENT_UPDATE_NOT_APPLIED' in body['conversation_agent']['errors']
    assert '本轮修改尚未保存' in body['reply']
    assert body['conversation_agent']['model_calls'] <= 4
    assert not body['preference_state']['values']
    assert calls == (['places.lookup'] if dependent_lookup else [])
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        assert not task.preference_state['values']
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.requirement_update_unapplied'))
        assert event and event.payload['matching_completed'] is False
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.pending_input.message == GOLD['message']


@pytest.mark.parametrize('after_rejection', [False, True])
def test_captured_current_facts_and_hard_commute_evidence_are_actually_saved(agent, monkeypatch, after_rejection):  # noqa: F811
    repair_only_review(monkeypatch)
    calls = install_read_only_fakes(monkeypatch)
    payload = json.loads(json.dumps(GOLD['rejected_proposals'][0]))
    payload['calls'][0]['evidence_clauses'] = dict(GOLD['rejected_proposals'][1]['calls'][0]['evidence_clauses'], pets=4)
    corrected = ConversationWireStep.model_validate(payload).canonical(GOLD['message'])
    if after_rejection: agent.actions.append(failed_proposal())
    agent.actions.extend([corrected.model_dump(mode='json'),
        {'action':'answer','intent':'advise','reply':'本轮尚未取得可核实的房源报价和通勤，不会把未核实广告当作匹配。'}])
    response = post(agent, GOLD['message'])
    assert response.status_code == 200, response.text
    body = response.json()
    values = {v['field']:v for v in body['preference_state']['values']}
    assert values['budget.max_monthly_sgd']['value'] == 1887
    assert values['household.occupants']['value'] == 2
    assert values['destination.school']['value'] == 'NTU南洋商学院'
    assert values['commute.max_minutes']['value'] == 30
    assert values['commute.max_minutes']['strength'] == 'hard'
    assert values['commute.max_minutes']['evidence_text'] == '公共交通必须30分钟内'
    assert values['household.pets']['value'] == 'none'
    assert values['policy.visitors']['value'] == 'not_required'
    assert values['cooking.required']['value'] is False
    assert values['landlord_resident.accepted']['value'] is True
    assert body['conversation_agent']['final_answer_valid']
    assert 'RENTAL.REQUIREMENT_UPDATE_NOT_APPLIED' not in body['conversation_agent']['errors']
    assert calls[:3] == ['preferences.propose','places.lookup','listings.search']
    assert body['conversation_agent']['model_calls'] <= 4
    with agent.factory() as session:
        assert session.get(UserTask, agent.task).preference_state == body['preference_state']


def test_rejected_factual_only_place_proposal_does_not_become_a_housing_obligation(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    calls = install_read_only_fakes(monkeypatch)
    payload = json.loads(json.dumps(GOLD['rejected_proposals'][0]))
    payload['calls'] = payload['calls'][:2]  # No planned housing search/comparison.
    failure = LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        generation=GenerationResult(content=json.dumps(payload), model='mock-factual', usage=GenerationUsage()))
    agent.actions.extend([failure,
        {'action':'tools','calls':[{'tool':'places.lookup','query':'NTU南洋商学院'}]},
        {'action':'answer','intent':'advise','reply':'已查询NTU南洋商学院地点，这只是地点问题，不改变找房条件。'}])
    response = post(agent, '只是了解NTU南洋商学院在哪里，不修改找房条件')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert 'RENTAL.REQUIREMENT_UPDATE_NOT_APPLIED' not in body['conversation_agent']['errors']
    assert not body['preference_state']['values'] and calls == ['places.lookup']
