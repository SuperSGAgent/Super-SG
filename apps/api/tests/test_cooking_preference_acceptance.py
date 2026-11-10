import pytest

from api.domain.conversation_agent import ConversationContext
from api.domain.cooking_need import (
    cooking_requirement_evidence,
    effective_cooking_minimum,
)
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_need_changes import RentalNeedChanges
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('actor', ['', '我', '我们'])
@pytest.mark.parametrize('topic', ['做饭', '煮饭', '开火'])
@pytest.mark.parametrize('modifier', ['比较重要', '很重要', '是加分项', '只是加分项'])
def test_owned_preference_survives_actual_writer_without_invented_capability(topic, modifier, actor):
    message = actor + topic + modifier
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='current')
    action = RentalNeedChanges(cooking_required=True).to_action(message, prior_state=tools.state)
    result = tools.execute(action)
    assert result['status'] == 'staged_not_committed'
    value, = tools.state.values
    assert value.field == 'cooking.required' and value.value is True and value.strength == 'soft'
    assert value.evidence_text == message
    assert effective_cooking_minimum(tools.state) is None


@pytest.mark.parametrize('message', [
    '广告说做饭比较重要', '屋主说做饭比较重要', '如果做饭比较重要呢？',
    '做饭比较重要吗？', '我不是说做饭比较重要', '“做饭比较重要”',
    '做饭不重要', '做饭比较重要，但是我不需要做饭',
])
def test_preference_does_not_bypass_actor_modality_negation_or_conflict(message):
    assert not cooking_requirement_evidence(message)


def test_importance_remark_does_not_relax_saved_hard_requirement():
    state = PreferenceState(values=(PreferenceValue(field='cooking.required', value=True,
        strength='hard', source_message_id='before', evidence_text='必须做饭'),))
    action = RentalNeedChanges(cooking_required=True).to_action('做饭比较重要', prior_state=state)
    assert action.operations[0].s == 'hard'


@pytest.mark.parametrize('topic', ['小煮', '简单煮', '简单小煮'])
@pytest.mark.parametrize('suffix', ['就够', '就够了', '就行', '就行了'])
def test_light_cooking_composes_capability_and_sufficiency(topic, suffix):
    message = '能' + topic + suffix
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='current')
    result = tools.execute(RentalNeedChanges(cooking_minimum='light').to_action(message))
    assert result['status'] == 'staged_not_committed'
    assert effective_cooking_minimum(tools.state) == 'light'


@pytest.mark.parametrize('message', ['如果能简单小煮就够了', '广告说能简单小煮就够了',
    '不能简单小煮就够了', '能简单小煮就够了吗？'])
def test_light_sufficiency_still_requires_owned_affirmative_evidence(message):
    assert not cooking_requirement_evidence(message)
