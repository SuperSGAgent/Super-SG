"""Captured successful-over-limit measurements are not provider failures."""
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from test_rental_advice_delivery import fixture, preference
from test_rental_completion_failure_gold import mixed_current

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.services.rental_completion import (
    completion_failure_kind,
    controlled_scoped_gap,
)
from api.services.rental_progressive_gate import (
    current_plan,
    validate_personalized_delivery,
)

GOLD = json.loads((Path(__file__).parent/'fixtures/rental_modal_scope_gold.json').read_text())


def current_all_over():
    tools, rows, _ = mixed_current()
    decision = tools.decision(rows[0])
    tools.decision = lambda row: decision.model_copy(update={
        'listing_id':str(row.listing_id),'observation_id':str(row.observation_id)})
    tools.observations = {'ads':tools.observations['ads']}
    for index, raw in enumerate(GOLD['measured_over_goal']):
        source = deepcopy(raw)
        source.update(tool='commute.check', preference_identity=tools.search_identity)
        source['binding'].update(task_id=str(tools.task_id), catalog_revision='catalog-current')
        source['route']['expires_at'] = (datetime.now(UTC)+timedelta(minutes=5)).isoformat()
        tools.observations[f'measured-{index}'] = source
    unmeasured = rows[0].model_copy(update={'listing_id':uuid4(),'observation_id':uuid4()})
    tools.search_result = tools.search_result.model_copy(update={'listings':(*rows,unmeasured),'total':4})
    return tools, rows, unmeasured


def test_captured_three_successful_over_goal_routes_recover_as_scoped_gap_with_pending_not_excluded():
    tools, rows, unmeasured = current_all_over()
    assert completion_failure_kind(tools) is None
    plan = current_plan(tools)
    assert set(plan.excluded_ids) == {str(row.listing_id) for row in rows}
    assert plan.eligible_ids == (str(unmeasured.listing_id),)
    answer, reason = controlled_scoped_gap(tools)
    assert reason == 'scoped_hard_constraint_gap' and not answer.listing_ids
    assert '已排除' in answer.reply and '未测' in answer.reply and '不变' in answer.reply
    assert '不是全市场无房' in answer.reply
    assert '路线服务' not in answer.reply and '调用' not in answer.reply
    validate_personalized_delivery(answer, tools)


@pytest.mark.parametrize('change',['expired','foreign','different_catalog','different_state'])
def test_scoped_gap_requires_current_owned_measured_conflict(change):
    tools, _, _ = current_all_over()
    for source in tools.observations.values():
        if source.get('tool') != 'commute.check':continue
        if change == 'expired':source['route']['expires_at']='2000-01-01T00:00:00+00:00'
        elif change == 'foreign':source['binding']['task_id']=str(uuid4())
        elif change == 'different_catalog':source['binding']['catalog_revision']='old-catalog'
        else:source['preference_identity']='old-state'
    assert controlled_scoped_gap(tools) is None


def test_a_current_source_qualified_measured_choice_is_not_suppressed_by_another_over_limit_route():
    tools, row, _ = fixture()
    decision = tools.decision(row)
    tools.decision = lambda current: decision.model_copy(update={
        'listing_id':str(current.listing_id),'observation_id':str(current.observation_id)})
    tools.state = PreferenceState(revision=tools.state.revision,
        values=(*tools.state.values, preference('commute.max_minutes',30)))
    tools.search_identity = state_identity(tools.state)
    tools.observations['route']['preference_identity']=tools.search_identity
    tools.observations['route']['reference_goal_comparison']='within_reference_goal'
    other = row.model_copy(update={'listing_id':uuid4(),'observation_id':uuid4()})
    tools.search_result = tools.search_result.model_copy(update={'listings':(row,other),'total':2})
    source=deepcopy(tools.observations['route'])
    source.update(reference_goal_comparison='over_reference_goal', listing={'listing_id':str(other.listing_id),'observation_id':str(other.observation_id)})
    source['binding'].update(listing_id=str(other.listing_id),observation_id=str(other.observation_id))
    tools.observations['over']=source
    assert str(other.listing_id) in current_plan(tools).excluded_ids
    assert controlled_scoped_gap(tools) is None
