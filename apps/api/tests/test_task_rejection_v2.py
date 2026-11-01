"""Three error contracts; no exception prose becomes repair authority."""
import pytest
from pydantic import ValidationError

from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.services.conversation_transport import TaskUnderstandingV2
from api.services.rental_task_lifecycle import task_model_rejection


def test_normal_business_valueerror_is_finite_issue_without_pydantic_errors():
    assert task_model_rejection(ValueError('TASK.SOURCE_SCOPE_NOT_BOUND'), TaskUnderstandingV2) == (
        'TASK.SOURCE_SCOPE_NOT_BOUND', [{'path': 'task_context', 'reason': 'TASK.SOURCE_SCOPE_NOT_BOUND'}])


@pytest.mark.parametrize('prose', ['provider secret detail', 'TASK.SECRET_MATERIAL', 'TASK.SOURCE_SCOPE_NOT_BOUND secret'])
def test_unknown_business_error_never_leaks_arbitrary_exception_prose(prose):
    code, issues = task_model_rejection(ValueError(prose), TaskUnderstandingV2)
    assert code == 'TASK.INVALID_TYPED_PURPOSE'
    assert issues == [{'path': 'task_context', 'reason': code}]
    assert prose not in repr(issues)


def test_pydantic_schema_and_runtime_error_keep_their_actual_protocol():
    with pytest.raises(ValidationError) as invalid:
        TaskUnderstandingV2.model_validate({'changes': {'budget_ceiling_sgd': 'sensitive-invalid-input'}})
    code, issues = task_model_rejection(invalid.value, TaskUnderstandingV2)
    assert code == 'TASK.INVALID_TYPED_PURPOSE' and issues
    assert 'sensitive-invalid-input' not in repr(issues)
    failure = LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
        validation_issues=({'path': 'changes', 'reason': 'invalid_type'},))
    assert task_model_rejection(failure, TaskUnderstandingV2) == (
        'LLM.MALFORMED_RESPONSE', [{'path': 'changes', 'reason': 'invalid_type'}])
