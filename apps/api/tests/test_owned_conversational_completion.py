"""Consumed natural failures become development checks, never blind scores."""
import pytest

from api.domain.location_catalog import residential_alternatives, station_reference
from api.domain.preferences import RentalProfile, grounded_rental_profile
from api.domain.rental_decision import reported_roommate
from api.domain.rental_followthrough import valid_resume_quote
from api.domain.rental_progressive import (
    RentalTaskContextV2,
    RentalTaskState,
    bind_task_proposal_v2,
)
from api.domain.rental_user_choices import project_user_choices
from api.domain.room_requirement_proof import room_requirement_evidence
from api.services.search import resolve_search_locations


@pytest.mark.parametrize('text', [
    '也没有访客或宠物', '我没有宠物或者访客', '我们入住时不带访客或宠物',
    '没有访客和宠物', '我没有宠物、访客',
])
def test_shared_negative_object_disjunction_is_neither_not_positive_choice(text):
    facts = project_user_choices((text,))
    assert {(f.topic, f.value) for f in facts} == {
        ('pets', 'no_pets'), ('visitors', 'not_required')}
    assert all(text[slice(*f.span)] == f.quote for f in facts)


@pytest.mark.parametrize('text', [
    '我有访客或宠物', '我没有宠物或另一个要求',
    '广告说没有访客或宠物', '朋友说没有访客或宠物',
    '如果我没有访客或宠物呢？', '“我没有访客或宠物”',
])
def test_negative_coordination_cannot_borrow_unknown_or_nonactual_siblings(text):
    assert not project_user_choices((text,))


@pytest.mark.parametrize('text', [
    '我在办公室工作', '我是马来西亚女生，办公室工作，一个人住',
    '我是实际入住者，目前办公室工作。',
])
def test_owned_current_workplace_predicate_is_professional_without_repeated_preposition(text):
    assert grounded_rental_profile(RentalProfile.PROFESSIONAL, text)


@pytest.mark.parametrize('text', [
    '朋友办公室工作', '广告说办公室工作', '如果我办公室工作呢？',
    '我以前办公室工作', '我不是办公室工作', '“我办公室工作”',
])
def test_workplace_noun_does_not_prove_other_hypothetical_or_old_profile(text):
    assert not grounded_rental_profile(RentalProfile.PROFESSIONAL, text)


@pytest.mark.parametrize('raw,expected', [
    ('裕廊东、武吉巴督或登加', ('裕廊东', '武吉巴督', '登加')),
    ('Jurong East, Bukit Batok or Tengah', ('Jurong East', 'Bukit Batok', 'Tengah')),
    ('登加附近', ('登加',)),
])
def test_residential_town_union_is_not_one_ambiguous_station_name(raw, expected):
    assert residential_alternatives(raw) == expected
    result = resolve_search_locations(expected)
    assert result.status == 'resolved'
    assert 'tengah' in result.canonical_areas
    assert station_reference('Tengah') is None
    assert station_reference('登加') is None


@pytest.mark.parametrize('raw', [
    '裕廊东、未知街道', '120A Tengah Drive, Singapore 691120',
    '登加或', '不是登加或武吉巴督',
])
def test_town_registration_does_not_split_unknown_or_compound_address(raw):
    assert residential_alternatives(raw) == (raw,)


def factual(quote, *, modality='request', occurrence=None):
    return {'version': 'rental-task-context-v2', 'goals': [{'kind': 'factual',
        'actor': 'current_user', 'modality': modality, 'quote': quote,
        **({'occurrence': occurrence} if occurrence is not None else {})}]}


@pytest.mark.parametrize('message,quote', [
    ('顺便问，广告说 portable aircon，通常是移动空调而不是中央空调吧？',
        '通常是移动空调而不是中央空调吧'),
    ('假如我预算变成每月800，选择会不会明显少？只是讨论，不改预算。',
        '假如我预算变成每月800，选择会不会明显少'),
    ('如果我们以后只想花每月1100，是不是要牺牲些东西？',
        '如果我们以后只想花每月1100，是不是要牺牲些东西'),
    ('广告写着 portable aircon，这个词是什么意思？', '这个词是什么意思'),
    ('广告里的 common room 就是通常不自带卫生间的房间吗？',
        '广告里的 common room 就是通常不自带卫生间的房间吗'),
])
def test_question_about_hypothesis_is_only_a_current_response_act(message, quote):
    context = bind_task_proposal_v2(factual(quote), message=message)
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id='task', run_id='run', message_id='msg', epoch=0, base_revision=3,
        search_paused=True)
    accepted = state.accept_purpose(context, message=message, owned_ids=(),
        owned_context={k: getattr(state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')})
    assert accepted.search_paused and not accepted.nodes and not accepted.proposed_actions
    assert accepted.purpose.goals[0].modality == 'request'
    # Canonical JSON does not gain a new writable proof field or relabel facts.
    restored = RentalTaskContextV2.model_validate_json(context.model_dump_json())
    assert restored == context


@pytest.mark.parametrize('message,quote', [
    ('房东说，通常是移动空调吧？', '通常是移动空调吧'),
    ('房东说：“通常是移动空调吧？”', '通常是移动空调吧'),
    ('不是要问：如果预算800，会不会少很多？', '如果预算800，会不会少很多'),
    ('“如果预算800，会不会少很多？”只是引用。', '如果预算800，会不会少很多'),
    ('如果预算800，以后请解释选择。', '以后请解释选择'),
])
def test_noncurrent_source_or_future_question_does_not_gain_response_authority(message, quote):
    with pytest.raises(ValueError):
        bind_task_proposal_v2(factual(quote), message=message)


@pytest.mark.parametrize('message,quote', [
    ('以下是广告原文。会不会便宜？', '会不会便宜'),
    ('The following is text from an ad. Please explain the charges.', 'Please explain the charges'),
    ('会不会便宜，只是例句，不是我的请求。', '会不会便宜'),
    ('会不会便宜，房东说的。', '会不会便宜'),
    ('Is rent cheap, asked the landlord.', 'Is rent cheap'),
    ('会不会便宜，房东刚才说的。', '会不会便宜'),
    ('会不会便宜，不是我当前的请求。', '会不会便宜'),
    ('会不会便宜，not my current request.', '会不会便宜'),
])
def test_factual_proof_keeps_full_source_passage_and_postposed_attribution(message, quote):
    with pytest.raises(ValueError):
        bind_task_proposal_v2(factual(quote), message=message)


def test_response_occurrence_cannot_borrow_later_identical_current_question():
    quote = '会不会少很多'
    message = f'房东说：“{quote}？”我再问：{quote}？'
    with pytest.raises(ValueError):
        bind_task_proposal_v2(factual(quote, occurrence=0), message=message)
    assert bind_task_proposal_v2(factual(quote, occurrence=1), message=message)


def test_hypothetical_wire_modality_is_not_silently_promoted_to_request():
    with pytest.raises(ValueError):
        bind_task_proposal_v2(factual('如果预算800，会不会少很多', modality='hypothetical'),
            message='如果预算800，会不会少很多？')


@pytest.mark.parametrize('quote', ['解除暂停', '恢复比较', '现在解除暂停', '请恢复比较'])
def test_current_explicit_reversal_or_restoration_resumes(quote):
    assert valid_resume_quote(quote, quote)


@pytest.mark.parametrize('prefix,suffix', [
    ('不要', ''), ('我不是要', ''), ('没有同意', ''), ('昨天已经', ''),
    ('假设', ''), ('房东说：', ''), ('为什么要', '？'), ('“', '”只是引用'),
])
@pytest.mark.parametrize('quote', ['解除暂停', '恢复比较'])
def test_new_resume_operators_do_not_shed_parent_scope(prefix, suffix, quote):
    assert not valid_resume_quote(quote, prefix + quote + suffix)


def test_independent_signed_privacy_denial_does_not_deny_current_person_or_profile():
    text = '我是马来西亚女生，办公室工作，一个人住，要自己一间普通房，不是跟别人搭房。'
    assert reported_roommate((text,)) == 'female'
    assert grounded_rental_profile(RentalProfile.PROFESSIONAL, text)


@pytest.mark.parametrize('text', [
    '我是马来西亚女生', '我是中国女生', '我是新加坡华人女生',
    'I am a Malaysian woman', 'I am a Malaysian Chinese woman',
])
def test_literal_gender_is_not_lost_inside_a_closed_person_description(text):
    assert reported_roommate((text,)) == 'female'


@pytest.mark.parametrize('text', [
    '我是马来西亚女生的朋友', '房东说我是马来西亚女生',
    '如果我是马来西亚女生呢？', '“我是马来西亚女生”',
    '我替妹妹找房，我是马来西亚女生。',
    '我是马来西亚女生，以上只是广告里的描述。',
])
def test_descriptor_never_proves_source_hypothetical_or_poster_gender(text):
    assert reported_roommate((text,)) is None


def test_landlord_residence_alternative_is_not_speech_actor_of_later_user_choices():
    text = '屋主住不住都可以，不要求独卫，没有宠物，不抽烟。'
    assert {(f.topic, f.value) for f in project_user_choices((text,))} >= {
        ('pets', 'no_pets'), ('smoking', 'no_smoking')}


@pytest.mark.parametrize('text', [
    '屋主说住不住都可以，没有宠物，不抽烟。',
    '广告说屋主住不住都可以，没有宠物，不抽烟。',
    '假设屋主住不住都可以，没有宠物，不抽烟。',
])
def test_cohabitation_object_mask_never_hides_a_real_reporting_or_conditional_actor(text):
    assert not project_user_choices((text,))


def test_public_bathroom_acceptance_keeps_literal_signed_user_evidence():
    text = '房东同住可以，公用浴室也可以，没有宠物。'
    proof = next(p for p in room_requirement_evidence(text)
        if p.field == 'private_bathroom.required')
    assert proof.value is False
    assert text[slice(*proof.span)] == '公用浴室也可以'


@pytest.mark.parametrize('source,report', [
    ('限女生', '我是马来西亚女生，办公室工作，一个人住，不是跟别人搭房。'),
    ('仅华人', '我们是马来西亚华人夫妻，两个人都是日班办公室工作。'),
    ('仅夫妻', '我们是马来西亚华人夫妻。'),
    ('Chinese only', 'We are a Malaysian Chinese married couple.'),
])
def test_actual_literal_person_attribute_reaches_the_canonical_source_assessment(source, report):
    from test_rental_progressive_contract import decision
    result = decision(source, reports=(report,))
    assert result.conditions
    assert all(c.outcome == 'pass' for c in result.conditions
        if c.topic in {'occupant_gender', 'tenant_qualification'})


@pytest.mark.parametrize('source,report', [
    ('仅华人', '我们是马来西亚夫妻。'),
    ('仅华人', '我是马来西亚女生。'),
    ('仅华人', '广告说我们是马来西亚华人夫妻。'),
    ('仅夫妻', '如果我们是马来西亚夫妻呢？'),
    ('Chinese only', 'We are a Malaysian married couple.'),
    ('Chinese only', 'The landlord said we are a Malaysian Chinese couple.'),
])
def test_origin_adjective_never_implies_ethnicity_relationship_or_current_speaker(source, report):
    from test_rental_progressive_contract import decision
    result = decision(source, reports=(report,))
    assert any(c.outcome != 'pass' for c in result.conditions
        if c.topic == 'tenant_qualification')


@pytest.mark.parametrize('reports', [
    ('我是马来西亚女生，但实际入住者是马来西亚男生。',),
    ('我是马来西亚女生。', '但实际入住者是马来西亚男生。'),
    ('I am a Malaysian woman, actual occupants are Malaysian men.',),
])
def test_actual_occupant_descriptor_cannot_borrow_posters_gender(reports):
    from test_rental_progressive_contract import decision
    assert reported_roommate(reports) == 'male'
    result = decision('限女生', reports=reports)
    assert all(c.outcome != 'pass' for c in result.conditions if c.topic == 'occupant_gender')


@pytest.mark.parametrize('text', [
    '我是女生，以上只是广告里的描述。',
    '我是马来西亚女生，以上是我朋友的情况。',
])
def test_literal_and_described_persons_share_backward_qualification_guard(text):
    assert reported_roommate((text,)) is None


@pytest.mark.parametrize('source', ['仅华人', '仅夫妻'])
def test_friend_case_is_not_adopted_as_current_occupant_qualification(source):
    from test_rental_progressive_contract import decision
    result = decision(source, reports=('我们是马来西亚华人夫妻。以上是我朋友的情况。',))
    assert any(c.outcome != 'pass' for c in result.conditions if c.topic == 'tenant_qualification')


@pytest.mark.parametrize('text,expected', [
    ('实际入住者是中国女生。', 'female'),
    ('I am a Malaysian Chinese woman.', 'female'),
])
def test_explicit_actual_subject_and_sentence_punctuation_preserve_literal_gender(text, expected):
    assert reported_roommate((text,)) == expected


@pytest.mark.parametrize('untrusted', [
    '广告说实际入住者是男生。', '“实际入住者是男生”只是引用。',
    '如果实际入住者是男生呢？',
])
def test_untrusted_actor_declaration_does_not_change_actual_occupant_epoch(untrusted):
    assert reported_roommate(('我是马来西亚女生。', untrusted)) == 'female'


@pytest.mark.parametrize('role', ['实际入住者是我', '实际入住者为我'])
def test_explicit_actual_self_rebinding_is_not_a_posters_unrelated_self_report(role):
    assert reported_roommate(('我替弟弟找房，他是男生。', role + '，我是马来西亚女生。')) == 'female'


@pytest.mark.parametrize('source', ['仅华人', '仅夫妻'])
def test_current_contrast_connector_keeps_same_proven_actual_occupant(source):
    from test_rental_progressive_contract import decision
    result = decision(source, reports=('但实际入住者是马来西亚华人夫妻。',))
    assert all(c.outcome == 'pass' for c in result.conditions if c.topic == 'tenant_qualification')


def test_quoted_denial_operand_does_not_deny_an_independent_actual_question():
    message = '广告里写着“not my current request”，这句话是什么意思？'
    assert bind_task_proposal_v2(factual('这句话是什么意思'), message=message)


@pytest.mark.parametrize('message,quote', [
    ('会不会便宜，房东说的，仅供参考。', '会不会便宜'),
    ('Is rent cheap, asked the landlord, not me.', 'Is rent cheap'),
])
def test_complete_postposed_citation_is_not_undone_by_a_later_comma_adjunct(message, quote):
    with pytest.raises(ValueError):
        bind_task_proposal_v2(factual(quote), message=message)


@pytest.mark.parametrize('source', ['仅华人', '仅夫妻'])
def test_current_literal_identity_denial_withdraws_stale_positive_qualification(source):
    from test_rental_progressive_contract import decision
    result = decision(source, reports=('我们是马来西亚华人夫妻。', '更正，我们不是华人，也不是夫妻。'))
    assert any(c.outcome != 'pass' for c in result.conditions if c.topic == 'tenant_qualification')


def test_current_literal_gender_denial_cannot_borrow_previous_female():
    reports = ('我是马来西亚女生。', '实际入住者是我，我不是女生，是男生。')
    assert reported_roommate(reports) != 'female'


@pytest.mark.parametrize('denial', [
    '广告说我们不是华人，也不是夫妻。',
    '如果我们不是华人，也不是夫妻呢？',
    '“我们不是华人，也不是夫妻”只是广告里的描述。',
])
def test_nonactual_identity_denial_cannot_revoke_the_actual_occupants_qualification(denial):
    from test_rental_progressive_contract import decision
    result = decision('仅华人', reports=('我们是马来西亚华人夫妻。', denial))
    assert all(c.outcome == 'pass' for c in result.conditions if c.topic == 'tenant_qualification')


@pytest.mark.parametrize('source,prior,denial', [
    ('Chinese only', 'We are a Malaysian Chinese couple.', 'We are not Chinese.'),
    ('Couples only', 'We are a Malaysian Chinese couple.', 'We are not a couple.'),
    ('限女生', 'I am a Malaysian woman.', 'I am not female.'),
])
def test_sentence_punctuation_does_not_disable_literal_identity_withdrawal(source, prior, denial):
    from test_rental_progressive_contract import decision
    result = decision(source, reports=(prior, denial))
    assert any(c.outcome != 'pass' for c in result.conditions
        if c.topic in {'occupant_gender', 'tenant_qualification'})
