"""Explicit capability registration, with domain state and tools kept separate."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from api.platform.workflow_contracts import ToolRegistry


class CapabilityUnavailable(ValueError):
    pass


class InteractionContract(BaseModel):
    """Describes an admitted interface; never grants permissions or new tools."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    module: str
    accepted_inputs: tuple[Literal["text", "image", "audio"], ...] = ("text",)
    executable_tools: tuple[str, ...] = ()
    instruction: str = ("Offer only the declared current inputs/tools. Do not invite image/audio/file uploads "
        "or promise analysis/actions absent from this interface. This contract does not grant execution rights.")


@dataclass(frozen=True)
class CapabilityModule:
    name: str
    task_types: frozenset[str]
    state_model: type[BaseModel]
    tools: ToolRegistry
    run_turn: Callable[..., Any]
    prompt_role: str
    model_role: str
    version: str = "1"
    adapter_factory: Callable[..., Any] | None = None
    accepted_inputs: tuple[Literal["text", "image", "audio"], ...] = ("text",)

    def interaction_contract(self):
        return InteractionContract(module=self.name, accepted_inputs=self.accepted_inputs,
            executable_tools=tuple(sorted(self.tools.definitions)))


class CapabilityRegistry:
    def __init__(self, modules=()):
        self.modules = {}
        self.task_modules = {}
        for module in modules:
            self.register(module)

    def register(self, module):
        if module.name in self.modules or any(t in self.task_modules for t in module.task_types):
            raise ValueError("CAPABILITY.DUPLICATE_REGISTRATION")
        self.modules[module.name] = module
        self.task_modules.update({t: module.name for t in module.task_types})

    def for_task(self, task_type, *, enabled):
        name = self.task_modules.get(task_type)
        if name is None or name not in enabled:
            raise CapabilityUnavailable("CAPABILITY.NOT_AVAILABLE")
        return self.modules[name]
