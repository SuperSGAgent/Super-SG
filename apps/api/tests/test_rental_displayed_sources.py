"""Validated final source visibility is narrower than retrieval and eligibility."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from test_continued_comparison_goal import pending_fixture

from api.services.conversation_context import displayed_historical_rows
from api.services.rental_advice_delivery import source_advice_projection
from api.services.rental_displayed_sources import delivery_proof, proven_displayed_rows
from api.services.rental_source_consultation import consultation_ids


def delivery_fixture():
    tools, row, other = pending_fixture()
    # Supply the exact source-authored name in the captured detailed card as in
    # the real producer fixture, not a fabricated displayed-ID list.
    card = next(c for c in tools.observations['ads']['listings'] if c['listing_id'] == str(other.listing_id))
    card.update(address=other.address, title=other.title)
    for source in tools.sources.values():
        source['tool_run_id'] = str(uuid4())
    projection = source_advice_projection(tools, listing_ids=(row.listing_id,))
    run_id = uuid4()
    proof = delivery_proof(projection, tools, owner_id='owner', task_id=tools.task_id,
        run_id=run_id, message_id='delivered', sequence=1, epoch=0)
    payload = {'reply': projection.answer.reply, 'advisor': {'candidate_ids': [str(row.listing_id)]},
        'conversation_agent': {'final_answer_valid': True, 'context_epoch_start_turn': 0}}
    turn = SimpleNamespace(task_id=tools.task_id, workflow_run_id=run_id, client_message_id='delivered',
        sequence=1, user_message='继续比较，只比较两套。', assistant_reply=projection.answer.reply, response_payload=payload)
    run = SimpleNamespace(id=run_id, task_id=tools.task_id, client_message_id='delivered',
        status='completed', response_payload=deepcopy(payload))
    tool_runs = [SimpleNamespace(id=UUID(source['tool_run_id']), run_id=run_id,
        task_id=tools.task_id, status='succeeded', tool_name=source['tool'], result=tools.observations[handle])
        for handle, source in tools.sources.items()]
    arguments = {'turn': turn, 'run': run, 'tool_runs': tool_runs, 'owner_id': 'owner', 'task_id': tools.task_id, 'epoch': 0}
    return proof, arguments, tools, other


def test_actual_canonical_occurrence_proves_only_rendered_noncard_source():
    proof, args, tools, other = delivery_fixture()
    rows = proven_displayed_rows(proof, **args)
    assert [row['listing_id'] for row in rows] == [str(other.listing_id)]
    assert rows[0]['displayed_name'] == other.address
    assert other.listing_id not in source_advice_projection(tools, listing_ids=tuple(UUID(key) for key in proof['selected_ids'])).answer.listing_ids
    # This independent permission cannot be inferred from raw result lists.
    assert displayed_historical_rows({'search_result': tools.search_result.model_dump(mode='json')}) == []


@pytest.mark.parametrize('fault', [
    'missing', 'malformed', 'empty', 'hash', 'owner', 'task', 'run', 'client', 'sequence', 'epoch',
    'observation', 'observation_missing', 'span', 'text', 'span_bounds', 'failed_answer',
    'failed_run', 'run_reply', 'turn_reply', 'source_missing', 'source_task', 'source_run',
    'source_failed', 'source_result_failed', 'source_wrong_tool', 'source_observation', 'source_name', 'count', 'malformed_tool_id',
])
def test_unvalidated_hidden_foreign_or_malformed_proof_is_not_source_authority(fault):
    proof, args, _, _ = delivery_fixture()
    occurrence = proof['sources'][0]
    source = next(tool for tool in args['tool_runs'] if str(tool.id) == occurrence['tool_run_id'])
    if fault == 'missing': proof = None
    elif fault == 'malformed': proof['sources'] = 'not-a-list'
    elif fault == 'empty': proof['sources'] = [{}]
    elif fault == 'hash': proof['final_reply_sha256'] = '0' * 64
    elif fault == 'owner': proof['owner_id'] = 'other-owner'
    elif fault == 'task': proof['task_id'] = str(uuid4())
    elif fault == 'run': proof['run_id'] = str(uuid4())
    elif fault == 'client': proof['client_message_id'] = 'other-message'
    elif fault == 'sequence': proof['turn_sequence'] = 2
    elif fault == 'epoch': args['epoch'] = 2
    elif fault == 'observation': occurrence['observation_id'] = str(uuid4())
    elif fault == 'observation_missing': occurrence.pop('observation_id')
    elif fault == 'span': occurrence['start'] += 1
    elif fault == 'span_bounds': occurrence['end'] = 999999
    elif fault == 'text': occurrence['text'] = 'hidden source'
    elif fault == 'failed_answer': args['turn'].response_payload['conversation_agent']['final_answer_valid'] = False
    elif fault == 'failed_run': args['run'].status = 'failed'
    elif fault == 'run_reply': args['run'].response_payload['reply'] += 'tampered'
    elif fault == 'turn_reply': args['turn'].assistant_reply += 'tampered'
    elif fault == 'source_missing': args['tool_runs'] = []
    elif fault == 'source_task': source.task_id = uuid4()
    elif fault == 'source_run': source.run_id = uuid4()
    elif fault == 'source_failed': source.status = 'failed'
    elif fault == 'source_result_failed': source.result['status'] = 'failed'
    elif fault == 'malformed_tool_id': occurrence['tool_run_id'] = []
    elif fault == 'source_wrong_tool': source.tool_name = 'commute.compare'
    elif fault == 'source_observation':
        for row in source.result['listings']: row['observation_id'] = str(uuid4())
    elif fault == 'source_name':
        for row in source.result['listings']: row['address'] = 'unrelated source'
    elif fault == 'count': proof['sources'].append(deepcopy(occurrence))
    assert proven_displayed_rows(proof, **args) == []


def test_route_expiry_does_not_revoke_advertisement_read_permission():
    proof, args, tools, other = delivery_fixture()
    tools.observations['other-route']['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    assert [row['listing_id'] for row in proven_displayed_rows(proof, **args)] == [str(other.listing_id)]
    projection = source_advice_projection(tools, listing_ids=tuple(UUID(key) for key in proof['selected_ids']))
    assert len(projection.answer.travel_references) == 1 and '54分钟' not in projection.answer.reply


@pytest.mark.parametrize('message', ['暂停，核对Shared House广告原文。', '暂停，只核对Shared House那条广告原文。'])
def test_shared_alias_does_not_authorize_both_or_arbitrary_source(message):
    keys = (uuid4(), uuid4())
    tools = SimpleNamespace(message=message, historical_listing_ids=set(keys), baseline_listing_ids=(),
        source_consultation_refs=tuple({'listing_id': str(key), 'title': 'Shared House'} for key in keys))
    assert consultation_ids(tools) == ()


def test_exact_longer_displayed_name_uniquely_narrows_source_read():
    keys = (uuid4(), uuid4())
    tools = SimpleNamespace(message='暂停，只核对Shared House East广告原文。', historical_listing_ids=set(keys),
        baseline_listing_ids=(), source_consultation_refs=(
            {'listing_id': str(keys[0]), 'title': 'Shared House'},
            {'listing_id': str(keys[1]), 'title': 'Different title', 'displayed_name': 'Shared House East'}))
    assert consultation_ids(tools) == (keys[1],)


@pytest.mark.parametrize('where', ['run', 'turn'])
@pytest.mark.parametrize('value', [[], ['not-an-object'], True, 'not-an-object', None])
def test_malformed_persisted_response_shape_is_denied(where, value):
    proof, args, _, _ = delivery_fixture()
    args[where].response_payload = value
    assert proven_displayed_rows(proof, **args) == []


@pytest.mark.parametrize('where', ['run', 'turn'])
@pytest.mark.parametrize('field', ['conversation_agent', 'advisor'])
@pytest.mark.parametrize('value', [None, [], True, 'not-an-object'])
def test_malformed_nested_response_shape_is_denied(where, field, value):
    proof, args, _, _ = delivery_fixture()
    args[where].response_payload[field] = value
    assert proven_displayed_rows(proof, **args) == []


@pytest.mark.parametrize('field', ['listings', 'exploration_candidates'])
@pytest.mark.parametrize('value', [None, True, 'not-a-list', {}])
def test_malformed_source_read_collection_cannot_authorize(field, value):
    proof, args, _, _ = delivery_fixture()
    source = next(tool for tool in args['tool_runs'] if str(tool.id) == proof['sources'][0]['tool_run_id'])
    source.result = {**source.result, field: value}
    assert proven_displayed_rows(proof, **args) == []
