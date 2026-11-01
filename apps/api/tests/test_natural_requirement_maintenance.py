"""Real-journey development regressions; not replacement blind acceptance."""
import pytest

from api.domain.cooking_need import cooking_requirement_evidence
from api.domain.rental_followthrough import (
    has_reported_speech,
    valid_pause_quote,
)
from api.domain.rental_user_choices import project_user_choices
from api.domain.renter_actor import bind_renter_actor_context
from api.domain.room_requirement_proof import room_requirement_evidence


@pytest.mark.parametrize('text', [
    'any bills that are separately stated', 'separately stated bills',
    'Please explain separately stated bills', 'bills stated separately',
    'terms that are separately stated',
    'I can accept separately stated terms',
])
def test_descriptive_billing_participle_is_not_a_reporting_act(text):
    assert not has_reported_speech(text)


@pytest.mark.parametrize('text', [
    'The landlord stated that bills are separate',
    'The landlord stated that separately stated bills are extra',
    'The landlord clearly separately stated bills payable',
    'The letting agent separately stated bills payable',
    'The landlady separately stated bills payable',
    'The owner explicitly separately stated charges payable',
    'Bills are separately stated by the landlord',
])
def test_reporting_actor_and_passive_agent_are_not_descriptive_exemptions(text):
    assert has_reported_speech(text)


@pytest.mark.parametrize('tail', ['别急着铺一长串广告。', '稍后再读取广告。', '预算还没定。'])
def test_independent_later_topic_does_not_erase_complete_helper_pair_proof(tail):
    text = '我在帮表哥和他太太找房，他们夫妻两个人搬，我不入住。' + tail
    context = bind_renter_actor_context(reports=(text,), current_message=text,
        owned_context={'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'message'})
    assert context.actor_label == '表哥和他太太' and not context.inheritance_blocked
    assert text[slice(*context.span)] == context.quote


@pytest.mark.parametrize('text,required,minimum', [
    ("I don't need cooking. I work in an office.", False, None),
    ('能小煮更好', True, 'light'), ('小煮得允许', True, 'light'),
    ('小煮必须允许', True, 'light'),
    ("I eat out and don't need cooking.", False, None),
])
def test_signed_cooking_predicate_keeps_original_occurrence(text, required, minimum):
    proof, = cooking_requirement_evidence(text)
    assert (proof.required, proof.minimum) == (required, minimum)
    assert text[slice(*proof.span)]


@pytest.mark.parametrize('text', [
    '广告说小煮得允许', '如果小煮得允许呢？', '朋友说能小煮更好',
    '“小煮得允许”', '我需要做饭，我不需要做饭',
])
def test_cooking_syntax_does_not_override_source_or_signed_conflict(text):
    assert not cooking_requirement_evidence(text)


def test_shared_trailing_acceptance_proves_only_the_two_named_complements():
    text = 'Living with an owner and sharing a bathroom are fine'
    proofs = room_requirement_evidence(text)
    assert {(p.field, p.value) for p in proofs} == {
        ('landlord_resident.accepted', True), ('private_bathroom.required', False)}
    for proof in proofs:
        assert text[slice(*proof.span)].endswith('are fine')


@pytest.mark.parametrize('text,field,value', [
    ('浴室共用也行', 'private_bathroom.required', False),
    ('电费另算没关系', 'utilities_included.required', False),
    ('独卫当然方便', 'private_bathroom.required', True),
    ('家里有屋主没关系', 'landlord_resident.accepted', True),
])
def test_typed_relation_not_inferred_property_fact(text, field, value):
    proof, = room_requirement_evidence(text)
    assert (proof.field, proof.value, proof.span) == (field, value, (0, len(text)))


@pytest.mark.parametrize('text', [
    "I'm a man doing office work, a non-smoker without pets, and it will still be just me in the room.",
    "I'm a Malaysian Chinese man, a non-smoker without pets.",
])
def test_closed_non_smoking_pet_apposition_is_owned_not_a_listing_rule(text):
    assert any(p.topic == 'pets' and p.value == 'no_pets' for p in project_user_choices((text,)))
    assert not project_user_choices(('The landlord says a non-smoker without pets',))


@pytest.mark.parametrize('text', [
    'Leave the search and route work paused.',
    'Keep the search and route calculations paused.',
    '继续停着，不要新增搜索或路线。',
    "That's only a question: keep the S$1,000 ceiling and the pause.",
])
def test_exact_current_restrictive_maintenance_envelope(text):
    assert valid_pause_quote(text, text)


@pytest.mark.parametrize('text', [
    'The landlord said: leave the search and route work paused.',
    'If necessary, leave the search and route work paused.',
    '不要找便宜的房子。', '不要搜索太远的房源。',
    '不要继续停着，继续搜索。', '“继续停着，不要新增搜索或路线。”',
])
def test_maintenance_cannot_strip_attribution_condition_or_negation(text):
    assert not valid_pause_quote(text, text)


@pytest.mark.parametrize('text', ['也不恢复搜索', '不要恢复搜索',
    '我现在要求你：也不恢复搜索。', 'I am asking you to 不恢复搜索。',
    '不恢复搜索，不恢复路线。', '我现在要求你：不恢复搜索，不恢复路线。'])
@pytest.mark.parametrize('paused', [True, False])
def test_negated_resumption_can_only_retain_existing_pause(paused, text):
    from api.domain.rental_followthrough import (
        explicit_save_only,
        rental_search_control,
    )
    from api.domain.rental_progressive import BoundTaskControlV2, RentalTaskState
    assert valid_pause_quote(text, text)
    assert rental_search_control(text) is None
    assert not explicit_save_only(text, text)
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='u', task_id='t',
        run_id='r', message_id='m', epoch=0, base_revision=0, search_paused=paused)
    control = BoundTaskControlV2(action='pause', quote=text, span=(0, len(text)))
    identity = {'owner_id': 'u', 'task_id': 't', 'message_id': 'm', 'epoch': 0}
    if not paused:
        with pytest.raises(ValueError, match='PAUSE_MAINTENANCE_REQUIRES_EXISTING_STATE'):
            state.accept_control(control, message=text, owned_context=identity)
    else:
        saved = state.accept_control(control, message=text, owned_context=identity)
        reloaded = RentalTaskState.model_validate_json(saved.model_dump_json())
        assert reloaded.search_paused and reloaded.accepted_control == control


@pytest.mark.parametrize('tail', [
    '以上是广告里的原话，不是我的实际情况。',
    '上面的情况只是假设，不是当前安排。',
])
def test_later_backward_role_qualifier_still_governs_the_declaration(tail):
    text = '我在帮表哥和他太太找房，他们夫妻两个人搬，我不入住。' + tail
    context = bind_renter_actor_context(reports=(text,), current_message=text,
        owned_context={'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'message'})
    assert context.actor_label is None


@pytest.mark.parametrize('strength', ['soft', 'hard'])
def test_daylight_bonus_is_literal_opaque_preference_not_verified_window(strength):
    from api.domain.preferences import (
        PreferencePatch,
        PreferenceState,
        apply_preference_patch,
    )
    text = '安静、采光好会更喜欢，不过光线差一点也不是完全不看。'
    patch = PreferencePatch(base_revision=0, operations=[{'op': 'set', 'field': 'amenities',
        'value': '采光好', 'strength': strength, 'source_message_id': 'current', 'evidence_text': '安静、采光好会更喜欢'}])
    if strength == 'hard':
        with pytest.raises(ValueError):
            apply_preference_patch(PreferenceState(), patch, client_message_id='current',
                user_message=text, proposed_profile=None, strict_proposal=True)
    else:
        state = apply_preference_patch(PreferenceState(), patch, client_message_id='current',
            user_message=text, proposed_profile=None, strict_proposal=True).state
        saved, = state.values
        assert saved.value == '采光好' and saved.strength == 'soft'


@pytest.mark.parametrize('intro', [
    'The following is text from an advertisement.',
    'The following text is from the listing.',
    'Below is text from a listing.',
    'The following excerpt was copied from an advertisement.',
    'Below is an excerpt copied from a listing.',
    '以下是广告里的原话。',
])
def test_unquoted_source_passage_does_not_gain_renter_authority_at_full_stop(intro):
    text = intro + ' I do not require cooking. Pause the search.'
    assert not cooking_requirement_evidence(text)
    assert not valid_pause_quote('Pause the search.', text)


def test_source_passage_explicit_current_speaker_restoration_is_not_adoption():
    text = 'The following is text from an advertisement. I need cooking. But I do not need cooking.'
    proof, = cooking_requirement_evidence(text)
    assert proof.required is False
    assert text[slice(*proof.span)] == 'But I do not need cooking'


def test_later_independent_question_does_not_veto_english_current_cooking_assertion():
    text = "I eat out and don't need cooking. Could you compare two homes?"
    proof, = cooking_requirement_evidence(text)
    assert proof.required is False
    assert text[slice(*proof.span)] == "I eat out and don't need cooking"


@pytest.mark.parametrize('reported_return', [
    'The landlord said but I need this explained.',
    'If I moved, but I need this explained.',
    'I am not saying but I need this explained.',
    'The landlord said: But I need this explained.',
    'If this were my request: But I need this explained.',
    'I am not saying: But I need this explained.',
    'But I need this explained, the owner says.',
    'But I need this explained: only an example, not my current request.',
    'But I need cooking?', '但是我现在需要做饭？',
    'But I need cooking if I move.',
    'But I need cooking is the title of the advertisement.',
    'But I need a private room is only a chapter title.',
    'But I need S$1250 if I move.', 'But I need S$1250.50 if I move.',
    'But I need to know whether bills are included is only a chapter title.',
])
def test_source_passage_internal_return_words_cannot_restore_current_authority(reported_return):
    text = 'The following is text from an advertisement. ' + reported_return + ' Pause the search.'
    assert not valid_pause_quote('Pause the search.', text)


@pytest.mark.parametrize('current', [
    'But I need to know whether bills are included.',
    'But I need to know whether rent is fixed and bills are separate.',
    'But I need a room that is quiet and is private.',
])
def test_explicit_current_information_request_restores_speaker_not_rental_requirement(current):
    from api.domain.rental_followthrough import source_passage_open
    text = 'The following is text from an ad. ' + current + ' Pause the search.'
    assert not source_passage_open(text, text.index('Pause'))
    assert valid_pause_quote('Pause the search.', text)
