"""Controlled wire-size regression, not reconstruction of C29's live packet."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from api.domain.rental_progressive import OwnedComparisonGoalProposalV2
from api.llm.contracts import ModelEndpoint
from api.services.conversation_transport import TaskUnderstandingV2, native_tool_specs
from api.services.rental_task_lifecycle import model_input_admission, task_machine_json

C29_DESCRIPTION = (
    'Compare already disclosed advertisements only; requires an independently bound disclosed source scope. '
    'Finding or comparing new advertisements belongs to personal_comparison, not owned_comparison.')


@pytest.mark.parametrize('native', [False, True])
def test_same_schema_constraints_fit_without_relaxing_cumulative_admission(native):
    endpoint = ModelEndpoint('openai', 'http://127.0.0.1:1', 'no-network', '', None,
        {'json_object': True, 'json_schema': False}, True)
    release = SimpleNamespace(primary=endpoint, fallback=None, policy={}, prompt=lambda role: '')
    wire = native_tool_specs(task_context='rental-task-context-v2')
    old_wire = deepcopy(wire)
    current_description = OwnedComparisonGoalProposalV2.model_fields['kind'].description
    found = []

    def restore_description(value):
        if isinstance(value, dict):
            if value.get('description') == current_description:
                found.append(value)
                value['description'] = C29_DESCRIPTION
            for child in value.values():
                restore_description(child)
        elif isinstance(value, list):
            for child in value:
                restore_description(child)

    restore_description(old_wire)
    assert len(found) == 1

    def admission(spec, padding=0, spent=0):
        packet = {'context': 'x' * padding}
        if not native:
            packet['response_schema'] = spec[0]['function']['parameters']
        return model_input_admission(release,
            messages=[{'role': 'system', 'content': task_machine_json(packet)},
                {'role': 'user', 'content': '请只核对已经展示的第一条广告。'}],
            response_model=TaskUnderstandingV2, schema_name='rental_task_understanding_v2',
            tools=spec if native else None, spent=spent, token_limit=40000)

    # Synthetic context puts the retained old description 30 over the real
    # unchanged limit, matching the observed boundary without faking a packet.
    padding = 40030 - admission(old_wire)['total_planned_bound']
    assert padding > 0
    before, after = admission(old_wire, padding), admission(wire, padding)
    assert before['total_planned_bound'] == 40030 and not before['admitted']
    assert after['admitted'] and after['total_planned_bound'] < 40000
    assert before['input_bound'] - after['input_bound'] == (
        len(C29_DESCRIPTION.encode()) - len(current_description.encode()))
    assert not admission(wire, padding, 40001 - after['total_planned_bound'])['admitted']
    # Reverse only the prose edit: every constraint, required field, tool and
    # origin-binding argument is exactly unchanged.
    for item in found:
        item['description'] = current_description
    assert old_wire == wire
