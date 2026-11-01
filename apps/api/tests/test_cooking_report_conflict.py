"""A selected cooking clause cannot settle an opposing current renter report."""

import pytest
from test_task_correction_transport_integration import correction_tools

from api.domain.conversation_agent import UpdatePreferences
from api.domain.cooking_need import (
    cooking_requirement_evidence,
    cooking_requirement_predicate,
)
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_user_choices import project_user_choices


@pytest.mark.parametrize('negative', ['不需要能做饭', '不要求可以做饭', '不用能做饭', '不必可以做饭'])
def test_negative_capability_is_a_need_predicate_not_a_prohibition(negative):
    assert cooking_requirement_predicate(negative) == (False, None)
    assert cooking_requirement_predicate('不能做饭') is None


@pytest.mark.parametrize('positive,negative', [
    ('我必须能做饭', '而且不需要能做饭'),
    ('而且必须能做饭', '而且不需要能做饭'),
    ('我需要正常做饭', '我不需要做饭'),
])
@pytest.mark.parametrize('required', [True, False])
def test_full_report_conflict_rejects_selected_alias_and_direct_writer(positive, negative, required):
    message = '我一个人住，' + positive + '，' + negative + '。'
    index, quote = (1, positive) if required else (2, negative)
    assert not cooking_requirement_evidence(message)
    assert not cooking_requirement_evidence(quote, report=message, report_start=message.index(quote))
    assert not any(f.topic == 'cooking' for f in project_user_choices((message,)))
    tools = correction_tools(message)
    before = tools.state.model_dump(mode='json')
    resolution = resolve_need_changes(RentalNeedChanges(cooking_required=required,
        evidence_clauses={'cooking_required': index}), message, prior_state=tools.state,
        **tools.current_renter_actor_binding())
    validated = tools.validated_requirement_resolution(resolution)
    assert validated.accepted_action is None
    direct = UpdatePreferences.model_validate({'tool': 'preferences.propose',
        'operations': [{'f': 'cooking.required', 'v': required, 'q': quote, 's': 'hard'}]})
    with pytest.raises(ValueError):
        tools.prepare_preference_change(direct)
    with pytest.raises(ValueError):
        tools.execute(direct)
    assert tools.state.model_dump(mode='json') == before


@pytest.mark.parametrize('quote', ['不需要能做饭', '不要求可以做饭'])
def test_unopposed_current_negative_remains_supported_with_exact_span(quote):
    message = '我一个人住，' + quote + '。'
    proofs = cooking_requirement_evidence(quote, report=message, report_start=message.index(quote))
    assert len(proofs) == 1 and proofs[0].required is False
    assert message[slice(*proofs[0].span)] == quote
    assert proofs[0].actor == 'self'
