"""An unfinished internal search pool is not a successful user-facing result."""
from copy import deepcopy
from uuid import uuid4

import pytest
from test_rental_advice_delivery import fixture

from api.services.rental_completion import blocked_answer


@pytest.mark.parametrize('failure', [
    'absent', 'running', 'failed', 'foreign', 'observation', 'catalog',
    'unregistered', 'empty', 'state',
])
def test_internal_pool_does_not_prove_successful_source_receipt(failure):
    tools, _, _ = fixture()
    source = tools.observations['ads']
    if failure == 'absent':
        tools.observations = {}
    elif failure in {'running', 'failed'}:
        source['status'] = failure
    elif failure == 'foreign':
        source['binding']['task_id'] = str(uuid4())
    elif failure == 'observation':
        source['listings'][0]['observation_id'] = str(uuid4())
    elif failure == 'catalog':
        source['catalog_revision'] = 'another-catalog'
    elif failure == 'unregistered':
        tools.sources.pop('ads')
    elif failure == 'empty':
        tools.search_result = tools.search_result.model_copy(update={'listings': (), 'total': 0})
    else:
        tools.search_identity = 'old-state'
    before = deepcopy((tools.state, tools.observations, tools.search_result))
    reply = blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED')
    assert '本轮查到了候选广告' not in reply.reply
    assert '不能据此说没有房源' in reply.reply
    assert not reply.listing_ids
    assert (tools.state, tools.observations, tools.search_result) == before


@pytest.mark.parametrize('tool', ['listings.search', 'listings.detail'])
def test_current_completed_source_can_truthfully_disclose_candidate_not_match(tool):
    tools, _, _ = fixture()
    source = tools.observations['ads']
    source['tool'] = tool
    tools.sources['ads']['tool'] = tool
    if tool == 'listings.detail':
        source['listing'] = source.pop('listings')[0]
    reply = blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED')
    assert '本轮查到了候选广告' in reply.reply
    assert '不代表已经符合' in reply.reply
    assert not reply.listing_ids
