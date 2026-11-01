"""Transport failure is not evidence that the user failed to specify a task."""
import pytest
from test_rental_task_lifecycle_v2 import tools_for

from api.domain.conversation_language import response_language
from api.services.rental_completion import finalize_task_turn


@pytest.mark.parametrize("message,required,forbidden", [
    ("请帮我找两个房间。", "暂时没能处理", "请说明"),
    ("Please find two rooms for me.", "could not process", "Please clarify"),
])
def test_model_unavailable_has_honest_non_authorizing_failure_receipt(message, required, forbidden):
    tools = tools_for()
    tools.message = message
    tools.response_language = response_language((message,))
    tools.task_state = tools.task_state.model_copy(update={"purpose": None})
    before = tools.state.model_dump()
    answer, state, proof = finalize_task_turn(tools, author_failed=True)
    assert required in answer.reply and forbidden not in answer.reply
    assert proof["status"] == "unknown"
    assert "model_understanding_available" in proof["missing"]
    assert not proof["new_execution"] and not proof["independent_pause_applied"]
    assert not answer.listing_ids and not answer.citations and not state.completion
    assert tools.state.model_dump() == before


def test_actual_missing_purpose_without_model_failure_still_requests_clarification():
    tools = tools_for()
    tools.task_state = tools.task_state.model_copy(update={"purpose": None})
    answer, _, proof = finalize_task_turn(tools, author_failed=False)
    assert "请说明" in answer.reply and proof["status"] == "unknown"
