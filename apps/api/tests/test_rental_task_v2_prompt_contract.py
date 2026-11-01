"""The opt-in compact protocol must not inherit legacy wire instructions."""
from types import SimpleNamespace

from api.llm.conversation_prompts import NATIVE_PROMPT, SYSTEM_PROMPT
from api.llm.releases import ResolvedAgentRelease
from api.llm.runtime import AgentRuntime
from api.llm.task_conversation_prompts import TASK_V2_PROMPT


def test_distinct_protocol_role_preserves_legacy_and_release_overrides():
    release = SimpleNamespace(behavior={})
    assert ResolvedAgentRelease.prompt(release, 'rental_conversation') == SYSTEM_PROMPT
    assert ResolvedAgentRelease.prompt(release, 'rental_conversation_native') == NATIVE_PROMPT
    assert ResolvedAgentRelease.prompt(release, 'rental_task_v2') == TASK_V2_PROMPT
    assert '{"action":"tools","calls"' not in TASK_V2_PROMPT
    release.behavior = {'prompts': {'rental_conversation': 'owned legacy customization'}}
    assert ResolvedAgentRelease.prompt(release, 'rental_conversation') == 'owned legacy customization'
    assert ResolvedAgentRelease.prompt(release, 'rental_task_v2') == TASK_V2_PROMPT


def test_v2_runtime_uses_one_policy_message_without_interleaved_system_roles():
    runtime = SimpleNamespace(release=SimpleNamespace(prompt=lambda role: TASK_V2_PROMPT))
    prepared = AgentRuntime._messages(runtime, 'rental_task_v2', [
        {'role': 'system', 'content': 'qualified context and schema'},
        {'role': 'user', 'content': 'find a room'},
        {'role': 'assistant', 'content': 'prior visible response'},
    ])
    assert prepared[0] == {'role': 'system', 'content': TASK_V2_PROMPT + '\n\nqualified context and schema'}
    assert [row['role'] for row in prepared] == ['system', 'user', 'assistant']
    assert len(TASK_V2_PROMPT.encode('utf-8')) < 6000
