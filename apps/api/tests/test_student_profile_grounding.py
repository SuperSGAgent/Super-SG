import pytest

from api.domain.preferences import RentalProfile, grounded_rental_profile


@pytest.mark.parametrize('message', [
    '我在 United World College 上学，一个人租合租单间，预算1500新币，立即入住，请帮我找附近房源。',
    '我在NUS上学。', '我目前在SMU就读。', '实际入住者在学校上学。',
    '我就读于NTU。', 'I am a student at National University of Singapore.',
    'I am a student at UWC.', 'We are students.',
])
def test_current_schooling_is_grounded_student_status(message):
    assert grounded_rental_profile(RentalProfile.STUDENT, message)


@pytest.mark.parametrize('message', [
    '假如我在NUS上学。', '我以前在NUS上学。', '我不在NUS上学。',
    '我在NUS不上学。', '我在NUS不再上学。', '我在NUS工作。',
    '我朋友在NUS上学。', '我说“我在NUS上学”只是举例。',
    '广告写我在NUS上学。', 'If I study at NUS, what then?',
    'I used to study at NUS.', 'I do not study at NUS.',
    'I am studying in my bedroom.', 'I study at the library.',
    '我在家读书。', '我在图书馆读书。', '我在NUS没有上学。', '我在NUS不打算上学。',
    '我就读于NTU，不过那是以前的事。',
    '我在NUS准备上学。', '我在NUS将要上学。', '我在NUS还没正式上学。',
    '我在NUS不一定上学。', '我在NUS计划明年就读。',
])
def test_other_actor_modality_and_workplace_do_not_prove_student(message):
    assert not grounded_rental_profile(RentalProfile.STUDENT, message)


def test_owned_actual_renter_implicit_schooling_uses_shared_actor_proof():
    from api.domain.renter_actor import bind_renter_actor_context
    message = '我替爸爸找房，我不入住。他目前在NUS上学，一个人入住。'
    context = bind_renter_actor_context(reports=(message,), current_message=message,
        owned_context={'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'now'})
    assert grounded_rental_profile(RentalProfile.STUDENT, message, actor_context=context)


def test_nonresident_poster_cannot_supply_new_student_role():
    from api.domain.renter_actor import bind_renter_actor_context
    message = '我现在在UWC上学，但我只是帮爸爸找房，我不会入住。'
    context = bind_renter_actor_context(reports=(message,), current_message=message,
        owned_context={'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'now'})
    assert not grounded_rental_profile(RentalProfile.STUDENT, message, actor_context=context)


def test_past_qualification_belongs_to_its_adjacent_assertion_not_all_prior_statuses():
    assert grounded_rental_profile(RentalProfile.STUDENT,
        '我在NUS上学。以前我在NTU上学，不过那是以前的事。')
