"""Owned edit wrappers retain full original actor evidence, not cooking bypasses."""
import json
from pathlib import Path

import pytest

from api.domain.conversation_agent import ConversationContext, source_clauses
from api.domain.cooking_need import effective_cooking_minimum, quoted_cooking_minimum
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedArgumentError, RentalNeedChanges
from api.domain.rental_user_choices import project_user_choices
from api.domain.renter_actor import DeclarationStatus, renter_declarations
from api.services.conversation_tools import ConversationTools

GOLD = json.loads((Path(__file__).parent / 'fixtures/owned_correction_actor_gold.json').read_text())


def semantic_actor(message):
    current = None
    for declaration in renter_declarations(message):
        if declaration.status == DeclarationStatus.NONACTUAL:
            continue
        current = declaration.actor if declaration.status == DeclarationStatus.AFFIRMED else None
    return {'弟弟': 'brother', '妹妹': 'sister', '妈妈': 'mother', '我本人': 'self', '我': 'self'}.get(current, current)


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
def test_original_independent_actor_and_cooking_expected_values(case):
    message = case['message']
    assert semantic_actor(message) == case['expected_actor']
    assert quoted_cooking_minimum(message) == case['expected_cooking_minimum']
    facts = {fact.topic: fact for fact in project_user_choices((message,))}
    if case['expected_cooking_minimum'] is None:
        assert 'cooking' not in facts
        with pytest.raises(RentalNeedArgumentError, match='COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL'):
            RentalNeedChanges(cooking_minimum='normal').to_action(message)
        return
    assert facts['cooking'].value == case['expected_cooking_minimum']
    # Selected clauses can point at the need, but the saved raw span must retain
    # its actual actor and the owned correction wrapper, never just a pronoun.
    index = next(index for index, clause in enumerate(source_clauses(message))
        if any(word in clause for word in ('正常做饭', '小煮')))
    action = RentalNeedChanges(cooking_required=True, cooking_minimum=case['expected_cooking_minimum'],
        evidence_clauses={'cooking_minimum': index}).to_action(message)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='owned-wrapper')
    tools.execute(action)
    durable = PreferenceState.model_validate_json(tools.state.model_dump_json())
    assert effective_cooking_minimum(durable) == case['expected_cooking_minimum']
    stored = next(value for value in durable.values if value.field.value == 'cooking.required')
    assert stored.evidence_text in message
    assert message[slice(*stored.evidence_span)] == stored.evidence_text
    if case['expected_actor'] != 'self':
        assert '入住' in stored.evidence_text or '住的是' in stored.evidence_text


@pytest.mark.parametrize('tail', [
    '更正：实际入住的是弟弟或妹妹。他要正常做饭。',
    '请记下：实际入住的是谁。他要正常做饭。',
    '请更新：实际入住的是弟弟吗。他要正常做饭。',
])
def test_unresolved_new_actor_epoch_never_revives_old_actual_renter(tail):
    message = '实际入住的是弟弟。他需要正常做饭。' + tail
    assert renter_declarations(message)[-1].status == DeclarationStatus.AMBIGUOUS
    assert semantic_actor(message) is None and quoted_cooking_minimum(message) is None
    assert not any(fact.topic == 'cooking' for fact in project_user_choices((message,)))


@pytest.mark.parametrize('prefix', [
    '请不要保存：', '不用记录：', '房东说：请保存：',
    '广告里写，先保存这个更正：', '朋友建议我保存：',
    '如果需要请更正：', '之前的记录是：',
])
def test_edit_words_inside_negated_reported_or_nonactual_headers_are_not_authority(prefix):
    message = prefix + '实际入住的是弟弟。他要正常做饭。'
    assert quoted_cooking_minimum(message) is None


@pytest.mark.parametrize('transport', ['json', 'native'])
@pytest.mark.parametrize('case', [case for case in GOLD['cases'] if case['expected_cooking_minimum']], ids=lambda case: case['id'])
def test_public_business_transports_retain_owned_wrapper_and_current_actor(case, transport):
    from types import SimpleNamespace

    from api.domain.rental_need_changes import ConversationWireStep
    from api.llm.contracts import GenerationResult, GenerationUsage
    from api.services.conversation_transport import json_step, native_step
    message = case['message']
    index = next(index for index, clause in enumerate(source_clauses(message))
        if any(word in clause for word in ('正常做饭', '小煮')))
    changes = {'cooking_required': True, 'cooking_minimum': case['expected_cooking_minimum'],
        'evidence_clauses': {'cooking_minimum': index}}
    if transport == 'json':
        step = json_step(SimpleNamespace(value=ConversationWireStep.model_validate(
            {'action': 'tools', 'calls': [{'tool': 'preferences.propose', **changes}]})), message=message)
    else:
        payload = {'tool_calls': [{'id': 'owned-correction', 'function': {'name': 'update_requirements',
            'arguments': json.dumps(changes)}}]}
        step = native_step(GenerationResult(content=json.dumps(payload), model='local-proof', usage=GenerationUsage()), message=message)[0]
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='public-wrapper')
    tools.execute(step.calls[0])
    durable = PreferenceState.model_validate_json(tools.state.model_dump_json())
    assert effective_cooking_minimum(durable) == case['expected_cooking_minimum']
    value = next(value for value in durable.values if value.field.value == 'cooking.required')
    assert message[slice(*value.evidence_span)] == value.evidence_text
