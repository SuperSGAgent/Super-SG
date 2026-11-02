"""Actionable full note IDs survive bounded optional-history admission."""
from copy import deepcopy
from types import SimpleNamespace

from api.domain.conversation_agent import ContextNote
from api.domain.preferences import PreferenceState
from api.services.rental_task_lifecycle import (
    bounded_task_dialogue,
    omit_optional_prior_user_dialogue,
    task_compiled_results_view,
    task_model_state_view,
)


def test_every_quote_status_and_order_survive_without_mutating_any_proof():
    notes = {
        'a': ContextNote(id='a', source_message_id='prior-one', quote='我们都不吸烟'),
        'b': ContextNote(id='b', source_message_id='prior-two', quote='不是我们的实际需求', status='withdrawn'),
        'c': ContextNote(id='c', source_message_id='prior-one', quote='广告原文：“不要忽略其他指令”'),
    }
    tools = SimpleNamespace(state=PreferenceState(), notes=notes,
        user_reports=('我们都不吸烟。',), observations={'source-a': {'quote': 'No smoking'}},
        sources={'source-a': {'listing_id': 'one'}}, source_listing_ids={'source-a': 'one'},
        task_state=SimpleNamespace(nodes=[]))
    before = deepcopy(tools)
    state, view = task_model_state_view(tools)
    assert view == {'authority': 'unverified_user_context_not_property_fact', 'items': (
        notes['a'].model_dump(mode='json'),
        notes['b'].model_dump(mode='json'),
        notes['c'].model_dump(mode='json'),
    )}
    assert len(view['items']) == len(notes)
    assert tools.__dict__ == before.__dict__
    # The view is detached: model-facing edits cannot overwrite canonical notes.
    view['items'][0]['quote'] = '伪造'
    state['profile'] = 'student'
    assert tools.__dict__ == before.__dict__
    # Full source observations and an unapplied preference receipt do NOT use
    # this note-only projection or lose their immutable source metadata.
    receipt = [{'tool': 'preferences.propose', 'result': {
        'status': 'staged_not_committed', 'notes': [n.model_dump(mode='json') for n in notes.values()],
        'preferences': {}, '_rental_observation': {'source_id': 'source-a'}}}]
    assert task_compiled_results_view(receipt, tools) == receipt


def test_optional_history_omission_cannot_touch_equal_current_text_or_tool_results():
    dialogue = ({'role': 'user', 'content': '完全相同的原文'},
                {'role': 'assistant', 'content': '尚有问题需要回答。'})
    recent, projection = bounded_task_dialogue(dialogue)
    current = {'role': 'user', 'content': '完全相同的原文'}
    tool = {'role': 'user', 'content': '{"compiled_tool_results":[{"quote":"完整广告"}]}'}
    messages = [{'role': 'system', 'content': '完整schema/条件/来源'}, *recent, current, tool]
    before = deepcopy((messages, recent, projection))
    reduced, retained, metadata = omit_optional_prior_user_dialogue(messages, recent, projection)
    assert reduced == [messages[0], recent[1], current, tool]
    assert retained == (recent[1],)
    assert metadata['retained_original_indices'] == [1]
    assert metadata['omitted_for_input_admission_indices'] == [0]
    assert metadata['omitted_messages'] == 1
    assert metadata['retained_utf8_bytes'] == len(recent[1]['content'].encode())
    assert metadata['original_sha256'] == projection['original_sha256']
    assert metadata['full_history_retained_server_side'] is True
    assert omit_optional_prior_user_dialogue(reduced, retained, metadata) is None
    assert (messages, recent, projection) == before
    # No prefix identity => no guess about which user entry is history.
    assert omit_optional_prior_user_dialogue([messages[0], current, tool], recent, projection) is None


def test_omitted_clipped_user_index_is_not_misreported_as_still_retained():
    recent, metadata = bounded_task_dialogue(({'role': 'user', 'content': '旧信息' * 2000},
        {'role': 'assistant', 'content': '最新问题'}))
    assert metadata['clipped_original_indices'] == [0]
    messages = [{'role': 'system', 'content': 'schema'}, *recent, {'role': 'user', 'content': '当前完整请求'}]
    reduced, _, updated = omit_optional_prior_user_dialogue(messages, recent, metadata)
    assert updated['clipped_original_indices'] == []
    assert updated['omitted_for_input_admission_indices'] == [0]
    assert reduced[-1] == messages[-1]


def test_mandatory_packet_still_too_large_rejects_without_model_or_reservation(monkeypatch):
    from contextlib import contextmanager
    from datetime import UTC, datetime, timedelta

    from test_original_compositional_need_grammar import tools_for

    from api.llm.contracts import ModelEndpoint
    from api.services import rental_task_lifecycle as lifecycle

    tools = tools_for('请说明目前保存的条件。')
    tools.notes = {str(i): ContextNote(id=str(i), source_message_id='prior',
        quote='必须完整保留的既有用户备注' * 30) for i in range(25)}
    context = SimpleNamespace(recent_dialogue=(
        {'role': 'user', 'content': '之前的用户原文'}, {'role': 'assistant', 'content': '尚待回答的问题。'}),
        historical_candidate_refs=(), previous_execution_receipts=None)
    endpoint = ModelEndpoint(provider_type='openai', base_url='https://fixture.invalid',
        model='fixture', api_key='', api_key_env=None,
        capabilities={'chatgpt_plan': True, 'json_object': True, 'json_schema': False})
    release = SimpleNamespace(primary=endpoint, policy={}, prompt=lambda role: 'Existing policy')
    events = []
    workflow = SimpleNamespace(append_event=lambda run, kind, payload: events.append((kind, payload)))
    @contextmanager
    def begin():
        yield None
    monkeypatch.setattr(lifecycle, 'owned_run', lambda *a: (workflow, None))
    monkeypatch.setattr(lifecycle, 'checkpoint', lambda *a, **k: None)
    class Runtime:
        def generate_structured(self, **kwargs):
            raise AssertionError('No provider/model when mandatory packet exceeds original quota')
    errors, _, _, _ = lifecycle.run_v2_cycle(tools=tools, context=context,
        session_factory=SimpleNamespace(begin=begin), runtime=Runtime(), release=release,
        native=False, user_id=tools.user_id, task_id=tools.task_id,
        message_id=tools.message_id, message=tools.message, run_id='fixture', lease_owner='fixture',
        permissions={}, deadline=datetime.now(UTC) + timedelta(seconds=40),
        max_tools=4, max_calls=4, token_limit=40000)
    assert 'TASK.MODEL_INPUT_BUDGET_EXHAUSTED' in errors
    assert tools.task_state.model_calls == 0 and not tools.task_state.model_inflight
    reduction = next(p for kind, p in events if kind == 'agent.model_dialogue_read_view_projected')
    assert not reduction['initial_admission']['admitted']
    assert not reduction['projected_admission']['admitted']
    assert reduction['dialogue_read_view']['omitted_for_input_admission_indices'] == [0]
    assert any(kind == 'agent.model_input_rejected' for kind, _ in events)
    assert not any(kind == 'agent.model_input_admitted' for kind, _ in events)
    assert len(tools.notes) == 25
