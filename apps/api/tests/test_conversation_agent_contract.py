import pytest
from pydantic import ValidationError

from api.domain.conversation_agent import (
    AgentStep,
    ConversationContext,
    UpdatePreferences,
)
from api.domain.preferences import PreferenceState


def test_noop_question_has_no_update_and_no_inferred_destination():
    step = AgentStep(action="answer", reply="NUS是新加坡国立大学。")
    assert not step.calls
    assert not ConversationContext(preferences=PreferenceState()).preferences.values


@pytest.mark.parametrize("value", [
    {"action": "answer", "reply": "", "calls": []},
    {"action": "tools", "reply": "已经查过", "calls": [{"tool": "listings.search"}]},
    {"action": "tools", "calls": [{"tool": "sql", "query": "select *"}]},
    {"action": "tools", "calls": [{"tool": "listings.search", "budget": 9000}]},
    {"action": "tools", "calls": [{"tool": "places.lookup", "query": ""}]},
])
def test_strict_action_tool_and_parameter_boundaries(value):
    with pytest.raises(ValidationError):
        AgentStep.model_validate(value)


def test_current_identity_is_server_bound_without_semantic_repair():
    action = UpdatePreferences(tool="preferences.propose", operations=[
        {"f": "utilities_included.required", "v": False, "s": "soft", "q": "包不包都可以"},
    ])
    patch = action.patch(7, "current-request")
    assert len(patch.operations) == 1
    assert patch.operations[0].value is False
    assert patch.operations[0].source_message_id == "current-request"
    assert patch.base_revision == 7


def test_place_tool_refuses_missing_or_whitespace_query_before_provider_call():
    import pytest
    from pydantic import ValidationError

    from api.domain.conversation_agent import LookupPlace
    for query in ["", " ", "\n\t"]:
        with pytest.raises(ValidationError):
            LookupPlace(tool="places.lookup", query=query)
    assert LookupPlace(tool="places.lookup", query=" NUS ").query=="NUS"
