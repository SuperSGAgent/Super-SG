"""Rental owns its interpretation, search, evidence validation and atomic commit."""

from api.domain.preferences import PreferenceState
from api.domain.workflows import TOOL_REGISTRY
from api.platform.capabilities import CapabilityModule
from api.platform.workflow_contracts import ToolRegistry
from api.services.conversation_agent import run_conversation_turn


def rental_module():
    return CapabilityModule(
        name="rental", task_types=frozenset({"find_home"}),
        state_model=PreferenceState, tools=ToolRegistry(TOOL_REGISTRY),
        run_turn=run_conversation_turn,
        prompt_role="rental_conversation", model_role="rental_intake")
