"""Presentation phase has evidence fields, never a second mutation surface."""
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from api.llm.contracts import LLMRuntimeError
from api.llm.schema_annotations import validation_schema
from api.llm.schema_factorization import factor_schema
from api.services.conversation_transport import (
    TaskFinalAnswerV2,
    TaskPresentationV2,
    _native_step_v2,
    decode_understanding_v2,
    native_tool_specs,
)


def test_presentation_schema_preserves_evidence_but_removes_mutation_graph():
    old = validation_schema(TaskFinalAnswerV2.model_json_schema())
    new = validation_schema(TaskPresentationV2.model_json_schema())
    assert new['additionalProperties'] is False
    assert new['properties'] == {k: v for k, v in old['properties'].items() if k != 'task_context'}
    assert 'RentalTaskProposalV2' not in new['$defs']
    encoded = lambda value: len(json.dumps(factor_schema(value), ensure_ascii=False,
        separators=(',', ':')).encode())
    assert encoded(old) - encoded(new) > 5000
    schema = native_tool_specs(final_only=True, allow_commute=True,
        task_context='rental-task-context-v2')[0]['function']['parameters']
    assert 'task_context' not in schema['properties']


@pytest.mark.parametrize('extra', [{'task_context': None}, {'task_context': {'control': 'resume'}},
    {'changes': {'budget_ceiling_sgd': 1}}, {'place': None}, {'journey': None},
    {'calls': [{'tool': 'listings.search'}]}])
def test_presentation_rejects_state_extensions_in_both_transports(extra):
    value = {'reply': '请确认具体校区。', **extra}
    with pytest.raises(ValidationError):
        TaskPresentationV2.model_validate(value)
    generation = SimpleNamespace(content=json.dumps({'tool_calls': [{'id': 'one',
        'function': {'name': 'respond', 'arguments': json.dumps(value)}}]}))
    with pytest.raises(LLMRuntimeError):
        _native_step_v2(generation, message='请问我校区。', preference_state=None, pending_input=None)


def test_presentation_decoder_cannot_produce_control_or_business_actions():
    value = TaskPresentationV2(reply='请确认具体校区。', intent='ask')
    step = decode_understanding_v2(value, message='请问我校区。')
    assert step.purpose is None and step.bound_control is None
    assert step.need_resolution is None and step.calls == ()
    assert step.draft.reply == value.reply
