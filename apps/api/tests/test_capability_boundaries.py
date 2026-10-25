"""A new module cannot inherit rental state, tools or task ownership by accident."""

import ast
from pathlib import Path

import pytest
from pydantic import BaseModel

from api.modules.rental import rental_module
from api.platform.capabilities import (
    CapabilityModule,
    CapabilityRegistry,
    CapabilityUnavailable,
)
from api.platform.workflow_contracts import (
    ToolRegistry,
    UnknownToolError,
    WorkflowPhase,
)


class BuyerState(BaseModel):
    maximum_price: int = 0


def test_independent_module_does_not_inherit_rental_state_or_tools():
    market = CapabilityModule("secondhand", frozenset({"secondhand"}), BuyerState,
                              ToolRegistry({}), lambda **kw: None, "secondhand", "conversation")
    registry = CapabilityRegistry([rental_module(), market])
    actual = registry.for_task("secondhand", enabled={"secondhand"})
    assert actual.state_model().model_dump() == {"maximum_price": 0}
    with pytest.raises(UnknownToolError):
        actual.tools.validate(name="preferences.propose", phase=WorkflowPhase.VALIDATING,
                              permissions={"listing:search"}, parameters={})
    with pytest.raises(CapabilityUnavailable):
        registry.for_task("find_home", enabled={"secondhand"})
    with pytest.raises(ValueError, match="DUPLICATE"):
        registry.register(rental_module())


def test_shared_platform_has_no_domain_or_concrete_persistence_imports():
    root = Path(__file__).parents[1] / "src/api/platform"
    for file in root.glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("api.domain", "api.services", "api.persistence", "api.modules")), file.name


def test_common_loop_refuses_unobserved_answer_and_repairs_with_same_budget():
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from api.llm.contracts import GenerationUsage
    from api.platform.model_loop import TurnBudget, run_model_loop

    class Answer(BaseModel):
        reply: str

    class Adapter:
        final_model = step_model = Answer

        def messages(self):
            return [{"role": "user", "content": "show actual items"}]

        def observation(self, value):
            return str(value)

        def validate_final(self, answer):
            if answer.reply != "No observed items":
                raise ValueError("UNOBSERVED_ITEM")

    answers = iter([Answer(reply="Invented item"), Answer(reply="No observed items")])
    runtime = SimpleNamespace(generate_structured=lambda **kw: SimpleNamespace(
        value=next(answers), generation=SimpleNamespace(model="qualified-model",
                                                      usage=GenerationUsage(total_tokens=10))))
    budget = TurnBudget(datetime.now(UTC) + timedelta(seconds=10), 2, 0, 100)
    result = run_model_loop(runtime=runtime,
                            module=CapabilityModule("generic", frozenset({"example"}), Answer,
                                ToolRegistry({}), lambda **kw: None, "conversation", "conversation"),
                            adapter=Adapter(), budget=budget, record_event=lambda *args: None)
    assert result.answer.reply == "No observed items"
    assert result.errors == ["UNOBSERVED_ITEM"]
    assert budget.model_calls == 2 and budget.total_tokens == 20 and budget.tool_calls == 0


def test_registered_input_contract_is_not_inherited_from_another_business():
    from api.modules.registry import independent_modules
    modules = independent_modules()
    market = modules.for_task("secondhand", enabled={"secondhand"}).interaction_contract()
    travel = modules.for_task("journey", enabled={"journey"}).interaction_contract()
    assert market.accepted_inputs == travel.accepted_inputs == ("text",)
    assert "products.search" in market.executable_tools and "journey.plan" not in market.executable_tools
    assert travel.executable_tools == ("journey.plan",)
    from api.services.conversation_transport import conversation_interaction
    assert "commute.compare" not in conversation_interaction(False).executable_tools


def test_admin_policy_can_explicitly_admit_modules_without_changing_legacy_defaults():
    from pydantic import ValidationError

    from api.routes.admin_llm import BehaviorProfileInput, PolicyProfileInput
    legacy = PolicyProfileInput(name="legacy", allowed_roles=["intent", "rental_intake"])
    assert legacy.enabled_capabilities == []
    admitted = PolicyProfileInput(name="modular", allowed_roles=["conversation"], enabled_capabilities=["journey", "secondhand"])
    assert admitted.enabled_capabilities == ["journey", "secondhand"]
    assert BehaviorProfileInput(name="modular", prompts={"capability_conversation": "registered tools only"})
    with pytest.raises(ValidationError):
        PolicyProfileInput(name="bad", allowed_roles=["intent"], enabled_capabilities=["journey"])
    with pytest.raises(ValidationError):
        PolicyProfileInput(name="bad", allowed_roles=["conversation"], enabled_capabilities=["arbitrary_plugin"])
