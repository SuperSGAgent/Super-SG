"""Bounded model/tool loop; domain adapters own context, tools and evidence rules.

No task table, rental schema, marketplace concept or semantic repair lives here.
The caller owns durable lease/events and atomic final state submission.
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from api.llm.contracts import LLMRuntimeError
from api.platform.metrics import timed


@dataclass
class TurnBudget:
    deadline: datetime
    max_model_calls: int
    max_tool_calls: int
    max_tokens: int
    model_calls: int = 0
    tool_calls: int = 0
    total_tokens: int = 0

    def remaining_seconds(self):
        return max(0.0, (self.deadline - datetime.now(UTC)).total_seconds())

    def allow_model(self):
        return (self.model_calls < self.max_model_calls and self.total_tokens < self.max_tokens
                and self.remaining_seconds() >= 1)

    def allow_tool(self):
        return self.tool_calls < self.max_tool_calls and self.remaining_seconds() >= 1


@dataclass
class LoopResult:
    answer: Any = None
    errors: list[str] = field(default_factory=list)
    model: str | None = None
    phases: list[dict] = field(default_factory=list)


def run_model_loop(*, runtime, module, adapter, budget, record_event):
    """Adapter methods never grant tools: invoke must enforce its module registry.

    Successful tool observations remain source data, not instructions. Validation
    repair shares the exact original call/time/token budget. No model fallback.
    """
    messages = adapter.messages()
    if not messages or messages[0]["role"] != "system":
        messages.insert(0, {"role": "system", "content": "You are Super."})
    system_context = messages[0]["content"] + "\n" + json.dumps({
        "interaction_contract": module.interaction_contract().model_dump(mode="json"),
    }, ensure_ascii=False, separators=(",", ":"))
    outcome = LoopResult()
    while budget.allow_model():
        last = budget.model_calls == budget.max_model_calls - 1
        budget.model_calls += 1
        response_model = adapter.final_model if last else adapter.step_model
        messages[0]["content"] = system_context + "\n" + json.dumps({
            "protocol_instruction": "Return ONLY JSON matching response_schema. Tools action contains typed calls only; answer uses this module's declared content fields and no tool calls. The last step uses the final-only schema (which may omit action/calls). Never add undeclared reply/reference fields. Never expose protocol fields to the user.",
            "response_schema": (runtime.response_schema(module.model_role, response_model)
                                if hasattr(runtime, "response_schema") else response_model.model_json_schema()),
            "valid_citation_handles": list(getattr(adapter, "sources", {})),
            "execution_budget": {"last_step_must_answer": last,
                "model_calls_remaining": budget.max_model_calls - budget.model_calls,
                "tool_calls_remaining": budget.max_tool_calls - budget.tool_calls},
        }, ensure_ascii=False, separators=(",", ":"))
        try:
            record_event("agent.phase", {"stage": "model", "step": budget.model_calls})
            with timed(outcome.phases, "model_generate_and_parse", step=budget.model_calls):
                generated = runtime.generate_structured(
                    role=module.model_role, prompt_role=module.prompt_role,
                    messages=messages, response_model=response_model,
                    schema_name="capability_final" if last else "capability_action",
                    temperature=0, max_output_tokens=800,
                    timeout_seconds=max(0.1, budget.remaining_seconds() - 0.5))
            outcome.model = generated.generation.model
            usage = generated.generation.usage
            budget.total_tokens += usage.total_tokens or sum(len(str(m)) for m in messages) // 2
            record_event("model.completed", {"model": outcome.model, "usage": {
                "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                "total_tokens": usage.total_tokens}})
            step = generated.value
            record_event("agent.proposed", step.model_dump(mode="json"))
        except LLMRuntimeError as exc:
            if exc.generation:
                budget.total_tokens += exc.generation.usage.total_tokens or 0
            outcome.errors.append(exc.code.value)
            record_event("agent.model_failed", {"code": exc.code.value,
                                                "issues": list(exc.validation_issues),
                                                "unverified_completion": exc.generation.content if exc.generation else None})
            if exc.code.value == "LLM.MALFORMED_RESPONSE":
                messages.append({"role": "user", "content": adapter.observation({
                    "protocol_error": exc.code.value, "issues": list(exc.validation_issues),
                    "instruction": "Correct the declared schema; nothing executed or committed."})})
                continue
            break
        messages.append({"role": "assistant", "content": step.model_dump_json()})
        if getattr(step, "action", "answer") == "answer":
            try:
                with timed(outcome.phases, "answer_validation"):
                    validated = adapter.validate_final(step)
            except ValueError as exc:
                outcome.errors.append(str(exc))
                record_event("agent.answer_rejected", {"code": str(exc)})
                messages.append({"role": "user", "content": adapter.observation({
                    "answer_rejected": str(exc), "instruction": (
                        adapter.validation_feedback(str(exc)) if hasattr(adapter, "validation_feedback")
                        else "Correct only from observed evidence; no business state has committed.")})})
                continue
            outcome.answer = validated if validated is not None else step
            return outcome
        for call in step.calls:
            if not budget.allow_tool():
                outcome.errors.append("AGENT.TOOL_BUDGET_EXHAUSTED")
                messages.append({"role": "user", "content": adapter.observation({
                    "tool_error": "AGENT.TOOL_BUDGET_EXHAUSTED"})})
                break
            budget.tool_calls += 1
            # The module's typed registry, durable authorization and source IDs
            # are enforced inside invoke; a refused call also consumes budget.
            record_event("agent.phase", {"stage": "tool", "tool": call.tool})
            with timed(outcome.phases, "tool_database_and_provider", tool=call.tool):
                observation = adapter.invoke(call, budget.tool_calls)
            messages.append({"role": "user", "content": adapter.observation(observation)})
    if not outcome.errors:
        outcome.errors.append("AGENT.BUDGET_EXHAUSTED")
    return outcome
