"""Control admission and completion must use the writer's owned provenance."""
import pytest
from test_task_correction_transport_integration import correction_tools

from api.domain.conversation_agent import UpdatePreferences
from api.domain.rental_followthrough import (
    explicit_save_only,
    rental_search_control,
    valid_pause_quote,
)
from api.domain.rental_update_obligation import UpdateTarget, staged_current_targets


@pytest.mark.parametrize('quote', [
    '先不要查房或路线', '暂时不用搜索和通勤', '请停止搜索与路线',
    '别再查房及路线', '不要继续查房以及通勤',
    '先别找房或算路线', '暂停新增找房和路线',
    '暂停新搜索和新路线', '不再找新房或测新路线',
    '先不用搜索以及计算新的通勤',
])
def test_negative_execution_target_list_can_prove_stop(quote):
    message = quote + '，先问我还缺什么信息。'
    assert valid_pause_quote(quote, message)
    assert rental_search_control(message) == 'pause'
    assert explicit_save_only(quote, message)


@pytest.mark.parametrize('message,quote', [
    ('广告说：“先不要查房或路线”。', '先不要查房或路线'),
    ('如果爸爸改变主意，先不要查房或路线。', '先不要查房或路线'),
    ('不要只查房或路线。', '不要只查房或路线'),
    ('不要暂停搜索和路线。', '暂停搜索和路线'),
    ('我不是说先不要查房或路线。', '先不要查房或路线'),
    ('不要找便宜的房子。', '不要找便宜的房子'),
    ('不要搜索太远的房源。', '不要搜索太远的房源'),
    ('如果爸爸需要，先别找房或算路线。', '先别找房或算路线'),
    ('屋主说：“暂停新增找房和路线”。', '暂停新增找房和路线'),
])
def test_reported_hypothetical_negated_or_clipped_pause_is_not_control(message, quote):
    assert not valid_pause_quote(quote, message)
    assert rental_search_control(message) != 'pause'


def father_tools():
    message = '爸爸确认了。他做日间办公室工作。'
    tools = correction_tools(message)
    tools.user_reports = ('我在帮爸爸找房，我本人不会搬进去。', message)
    return tools


def test_accepted_actual_renter_profile_discharges_only_its_current_target():
    tools = father_tools()
    call = UpdatePreferences(tool='preferences.propose', profile='professional')
    tools.execute(call)
    assert tools.state.profile.value == 'professional'
    assert UpdateTarget(field='profile', action='profile') in staged_current_targets(call, tools, 'message')
    assert not staged_current_targets(call, tools, 'another-message')


def test_same_value_current_actor_noop_uses_same_writer_proof():
    tools = father_tools()
    call = UpdatePreferences(tool='preferences.propose', profile='professional')
    tools.execute(call)
    tools.execute(call)
    assert UpdateTarget(field='profile', action='profile') in staged_current_targets(call, tools, 'message')


def test_profile_in_old_state_or_requester_only_does_not_complete_target():
    tools = father_tools()
    call = UpdatePreferences(tool='preferences.propose', profile='professional')
    tools.execute(call)
    tools.message = '我做日间办公室工作，但我是帮爸爸找房，我不会入住。'
    tools.user_reports = (tools.message,)
    with pytest.raises(ValueError, match='PROFILE_REQUIRES_CURRENT_LITERAL'):
        tools.prepare_preference_change(call)
    assert not staged_current_targets(call, tools, 'message')


def test_changed_owned_epoch_does_not_discharge_current_work():
    tools = father_tools()
    call = UpdatePreferences(tool='preferences.propose', profile='professional')
    tools.execute(call)
    tools.context_epoch_start_turn = 7
    assert not staged_current_targets(call, tools, 'message')
