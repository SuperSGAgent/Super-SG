"""Original compound STOP survives a failed real-path model and fresh SQL load."""
from rental_chat_test_support import USER_ID
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_progressive_contract import state
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401

from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import UserTask
from api.services.conversation_context import load_conversation_context


def test_original_compound_stop_persists_when_model_fails_and_cannot_retry(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    prior = state(('budget.max_monthly_sgd', 1000, 'hard', '1000以内'),
                  ('household.occupants', 1, 'hard', '一个人住'))
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = prior.model_dump(mode='json')
        task.preference_revision = prior.revision
    for _ in range(4):
        agent.actions.append(LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            generation=GenerationResult(content='{}', model='scripted-failure-no-network',
                usage=GenerationUsage(input_tokens=34000, output_tokens=1000, total_tokens=35000))))
    message = '先停下，不要继续搜或查路线，先把这次找房停住。'
    response = post(agent, message, revision=prior.revision, message_id='core37-stop')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['tool_calls'] == 0
    assert '已暂停' in body['reply']
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.search_paused
        current = session.get(UserTask, agent.task).preference_state
        assert current['values'] == prior.model_dump(mode='json')['values']
    calls = len(agent.calls)
    replay = post(agent, message, revision=prior.revision, message_id='core37-stop')
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == calls
