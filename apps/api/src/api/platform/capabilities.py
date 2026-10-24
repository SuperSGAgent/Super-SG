"""Explicit capability registration, with domain state and tools kept separate."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from api.platform.workflow_contracts import ToolRegistry


class CapabilityUnavailable(ValueError):
    pass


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
