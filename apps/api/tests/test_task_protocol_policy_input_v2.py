"""Version opt-in remains separate from default promotion or larger budgets."""
import pytest
from pydantic import ValidationError

from api.llm.releases import DEFAULT_POLICY
from api.routes.admin_llm import PolicyProfileInput


@pytest.mark.parametrize('version', [None, 'rental-task-context-v1', 'rental-task-context-v2'])
def test_known_task_protocol_is_explicit_and_does_not_change_policy_limits(version):
    policy = PolicyProfileInput(name='bounded local qualification', allowed_roles=['rental_intake'],
        conversation_task_context_version=version)
    assert policy.conversation_task_context_version == version
    assert policy.max_tool_calls_per_turn == 4
    assert policy.conversation_max_calls_per_turn == 4
    assert policy.max_output_tokens == 800
    assert DEFAULT_POLICY['conversation_task_context_version'] is None


@pytest.mark.parametrize('version', ['rental-task-context-v3', True])
def test_unknown_task_protocol_cannot_enter_policy_through_a_permissive_flag(version):
    with pytest.raises(ValidationError):
        PolicyProfileInput(name='unknown protocol', allowed_roles=['rental_intake'],
            conversation_task_context_version=version)
