"""Prior original F2 facts remain evidence, not new tool/source permission."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest
from test_current_destination_address import ORIGINAL, subject
from test_destination_policy_reuse import CASES

from api.domain.conversation_agent import ConversationContext
from api.domain.rental_execution_receipts import PreviousExecutionReceipts
from api.domain.rental_progressive import RentalTaskState, RentalWorkNode
from api.services.rental_destination_address import current_destination_address
from api.services.rental_execution_receipts import (
    previous_execution_model_view,
    project_place_receipt,
    project_search_receipt,
)
from api.services.rental_preferences import request_hash


def original_records():
    tools = subject()
    now = datetime(2026, 11, 2, 1, tzinfo=UTC)
    observed = now-timedelta(minutes=5)
    expiry = observed+timedelta(days=1)
    proof = current_destination_address(tools, ORIGINAL['canonical'])
    resolution = deepcopy(CASES[1]['expected'])
    resolution['query_text'] = proof.canonical
    node = RentalWorkNode(node_id='lookup', tool='places.lookup', parameters_sha256='fixture',
        status='succeeded', tool_run_id='lookup-tool')
    prefs = node.model_copy(update={'node_id':'prefs','tool':'preferences.propose','tool_run_id':'prefs-tool'})
    from api.services.rental_task_lifecycle import digest
    node=node.model_copy(update={'parameters_sha256':digest({'query':proof.canonical})})
    state = RentalTaskState(owner_id=tools.user_id, task_id=tools.task_id, run_id='original-run',
        message_id=tools.message_id, epoch=0, base_revision=1, nodes=(prefs,node))
    tool = NS(id='lookup-tool', task_id=tools.task_id, run_id='original-run', expected_preference_revision=1,
        status='succeeded', tool_name='places.lookup', parameters={'query':proof.canonical},
        result={'status':'succeeded','query':proof.canonical,'resolution_status':'resolved_reference',
            'resolution':resolution,'observed_at':observed.isoformat(),
            'reference_binding':{**proof.payload(),'reference_expires_at':expiry.isoformat(),
                'verified_address':resolution['standardized_address'],'provider_identity_scope':'campus_and_address'}})
    run = NS(id='original-run', task_id=tools.task_id, client_message_id=tools.message_id,
        expected_preference_revision=1, request_hash=request_hash(task_id=tools.task_id,
            client_message_id=tools.message_id, base_revision=1, message=tools.message))
    turn = NS(task_id=tools.task_id, workflow_run_id=run.id, client_message_id=tools.message_id,
        sequence=2, user_message=tools.message, preference_state=tools.state.model_dump(mode='json'),
        response_payload={'conversation_agent':{'final_answer_valid':True},'recommendation':{}})
    destination = NS(user_id=tools.user_id, task_id=tools.task_id, raw_text=proof.canonical,
        standardized_address=resolution['standardized_address'], postal_code=resolution['postal_code'],
        latitude=Decimal(str(resolution['latitude'])).quantize(Decimal('0.000001')),
        longitude=Decimal(str(resolution['longitude'])).quantize(Decimal('0.000001')),
        source_preference_revision=1, revision=1, is_current=True, expires_at=expiry,
        ambiguous=False, provider='onemap', provider_version='common-elastic-v2')
    task = NS(id=tools.task_id, user_id=tools.user_id, status='active')
    return {'task':task,'state':tools.state.model_copy(update={'revision':3}),'epoch':0,
        'destination':destination,'tool':tool,'run':run,'turn':turn,'checkpoint':state.model_dump(mode='json'),
        'prior_state':tools.original,'now':now}


def test_original_f2_provider_fact_and_original_times_survive_unrelated_need_revisions_without_writes():
    data = original_records()
    before = deepcopy(data)
    fact = project_place_receipt(**data)
    assert fact and fact.user_address == '7 Jurong West Street 41，邮编649414'
    assert fact.identity_scope == 'campus_and_address' and fact.campus_label == 'provider_named'
    assert fact.observed_at == data['now']-timedelta(minutes=5)
    assert fact.expires_at == data['destination'].expires_at
    again = project_place_receipt(**{**data,'now':data['now']+timedelta(minutes=1)})
    assert again.observed_at == fact.observed_at and again.expires_at == fact.expires_at
    assert again.read_at > fact.read_at
    assert data == before
    context = ConversationContext(preferences=data['state'], previous_execution_receipts=PreviousExecutionReceipts(place=fact))
    view = previous_execution_model_view(context)
    assert 'absence_does_not_mean_no_past_execution' in view['coverage']
    assert 'tool_run_id' not in str(view) and 'listing_id' not in str(view)
    assert context.historical_candidate_refs == ()


@pytest.mark.parametrize('damage', ['owner','task','epoch','school','endpoint','expired','bad_scope','bad_source','bad_span',
    'request','checkpoint','node','status','future','expired_binding','prior_state','notes_only'])
def test_foreign_reset_changed_expired_corrupt_and_notes_proofs_confer_no_fact(damage):
    data = original_records()
    if damage == 'owner':data['task'].user_id='foreign'
    elif damage == 'task':data['destination'].task_id='foreign'
    elif damage == 'epoch':data['epoch']=1
    elif damage == 'school':data['destination'].raw_text='OTHER SCHOOL'
    elif damage == 'endpoint':data['destination'].standardized_address='OTHER ADDRESS'
    elif damage == 'expired':data['destination'].expires_at=data['now']-timedelta(seconds=1)
    elif damage == 'bad_scope':data['tool'].result['reference_binding']['provider_identity_scope']='invented'
    elif damage == 'bad_source':data['tool'].result['resolution']['provider']='untrusted'
    elif damage == 'bad_span':data['tool'].result['reference_binding']['address_span']=[0,1]
    elif damage == 'request':data['run'].request_hash='corrupt'
    elif damage == 'checkpoint':data['checkpoint']={'epoch':0}
    elif damage == 'node':data['checkpoint']['nodes'][1]['status']='failed'
    elif damage == 'status':data['tool'].status='failed'
    elif damage == 'future':data['tool'].result['observed_at']=(data['now']+timedelta(days=1)).isoformat()
    elif damage == 'expired_binding':data['tool'].result['reference_binding']['reference_expires_at']=(data['now']-timedelta(seconds=1)).isoformat()
    elif damage == 'prior_state':data['prior_state']=None
    elif damage == 'notes_only':data['tool'].result={'status':'succeeded','query':ORIGINAL['canonical'],'notes':['649414']}
    assert project_place_receipt(**data) is None


def test_parent_institution_only_does_not_certify_user_campus_label():
    data = original_records()
    result = data['tool'].result
    result['resolution']['candidates'][0]['building']='CANADIAN INTERNATIONAL SCHOOL'
    result['reference_binding']['provider_identity_scope']='institution_and_address'
    fact=project_place_receipt(**data)
    assert fact and fact.campus_label=='user_reported'
    result['reference_binding']['provider_identity_scope']='campus_and_address'
    assert project_place_receipt(**data) is None


def test_no_current_receipt_is_not_a_claim_that_execution_never_happened():
    view=previous_execution_model_view(ConversationContext(preferences=original_records()['state']))
    assert view=={'coverage':'validated_current_only; absence_does_not_mean_no_past_execution'}


def search_records():
    data=original_records()
    data.pop('state');data.pop('prior_state')
    data['tool']=NS(**{**data['tool'].__dict__,'id':'search-tool','tool_name':'listings.search',
        'completed_at':data['now']-timedelta(minutes=4),
        'parameters':{'request':{'destination_anchors':[ORIGINAL['canonical']]}},
        'result':{'status':'succeeded','listings':[{'listing_id':'hidden-a'},{'listing_id':'hidden-b'}],
            'exploration_candidates':[{'listing_id':'hidden-b'}],
            'retrieval_reference':{'reference_address':data['destination'].standardized_address}}})
    from api.services.rental_task_lifecycle import digest
    data['checkpoint']['nodes'].append(RentalWorkNode(node_id='search',tool='listings.search',
        status='succeeded',parameters_sha256=digest(data['tool'].parameters),tool_run_id='search-tool').model_dump(mode='json'))
    return data


def test_successful_search_receipt_has_counts_not_hidden_source_access_or_matched_claims():
    data=search_records();fact=project_search_receipt(**data)
    assert fact and fact.returned_details==2 and fact.displayed==0 and fact.confirmed_matches==0
    assert fact.current_stock_or_fit is False
    assert 'hidden-a' not in fact.model_dump_json() and 'hidden-b' not in fact.model_dump_json()


@pytest.mark.parametrize('damage',['epoch','owner','address','query','future','corrupt'])
def test_search_receipt_cannot_borrow_a_foreign_or_different_endpoint(damage):
    data=search_records()
    if damage=='epoch':data['epoch']=1
    elif damage=='owner':data['task'].user_id='foreign'
    elif damage=='address':data['tool'].result['retrieval_reference']['reference_address']='OTHER'
    elif damage=='query':data['tool'].parameters['request']['destination_anchors']=['OTHER']
    elif damage=='future':data['tool'].completed_at=data['now']+timedelta(seconds=1)
    elif damage=='corrupt':data['tool'].result['listings']=[{}]
    assert project_search_receipt(**data) is None


@pytest.mark.parametrize('damage', ['observation_list', 'fields_list', 'span_none', 'point_nan'])
def test_corrupt_place_json_is_unavailable_not_an_exception(damage):
    data = original_records()
    if damage == 'observation_list':
        data['tool'].result['_rental_observation'] = [1]
    elif damage == 'fields_list':
        data['tool'].result['_rental_observation'] = {'fields': [1]}
    elif damage == 'span_none':
        data['tool'].result['reference_binding']['address_span'] = None
    else:
        data['destination'].latitude = Decimal('NaN')
    assert project_place_receipt(**data) is None


@pytest.mark.parametrize('damage', ['parameters_none', 'request_none', 'request_list', 'reference_list', 'listings_dict', 'recommendation_list'])
def test_corrupt_search_json_is_unavailable_not_an_exception(damage):
    data = search_records()
    if damage == 'parameters_none':
        data['tool'].parameters = None
    elif damage == 'request_none':
        data['tool'].parameters['request'] = None
    elif damage == 'request_list':
        data['tool'].parameters['request'] = [1]
    elif damage == 'reference_list':
        data['tool'].result['retrieval_reference'] = [1]
    elif damage == 'listings_dict':
        data['tool'].result['listings'] = {}
    else:
        data['turn'].response_payload['recommendation'] = [1]
    # Keep original node integrity valid to exercise nested JSON shape checks.
    from api.services.rental_task_lifecycle import digest
    data['checkpoint']['nodes'][-1]['parameters_sha256'] = digest(data['tool'].parameters)
    assert project_search_receipt(**data) is None


@pytest.mark.parametrize('observed,read,expiry,local_day,valid', [
    ('2026-11-01T18:15:32.908701+00:00', '2026-11-01T18:16:00+00:00', '2026-11-02T18:15:32+00:00', 2, True),
    ('2026-11-01T15:59:59+00:00', '2026-11-01T16:00:01+00:00', '2026-11-02T15:59:59+00:00', 1, True),
    ('2026-11-01T16:00:00+00:00', '2026-11-01T16:00:01+00:00', '2026-11-02T16:00:00+00:00', 2, True),
    ('2026-11-01T16:00:00+00:00', '2026-11-01T16:00:01+00:00', '2026-11-01T16:00:01+00:00', 2, False),
    ('2026-11-01T16:00:00+00:00', '2026-11-01T16:00:02+00:00', '2026-11-01T16:00:01+00:00', 2, False),
    ('2026-11-01T16:00:02+00:00', '2026-11-01T16:00:01+00:00', '2026-11-02T16:00:01+00:00', 2, False),
])
def test_receipt_model_view_displays_same_singapore_instant_and_server_validity_without_renewal(observed, read, expiry, local_day, valid):
    import json
    data = original_records()
    fact = project_place_receipt(**data).model_copy(update={
        'observed_at': datetime.fromisoformat(observed), 'read_at': datetime.fromisoformat(read),
        'expires_at': datetime.fromisoformat(expiry)})
    search = project_search_receipt(**search_records()).model_copy(update={'completed_at': fact.observed_at})
    receipts = PreviousExecutionReceipts(place=fact, search=search)
    context = ConversationContext(preferences=data['state'], previous_execution_receipts=receipts)
    original = receipts.model_dump_json()
    view = previous_execution_model_view(context)
    assert view['timezone'] == 'Asia/Singapore'
    assert view['place']['valid_at_read'] is valid
    assert datetime.fromisoformat(view['place']['observed_at']).day == local_day
    for field in ('observed_at', 'read_at', 'expires_at'):
        local = datetime.fromisoformat(view['place'][field])
        assert local == getattr(fact, field)
        assert local.utcoffset() == timedelta(hours=8)
    assert datetime.fromisoformat(view['search']['completed_at']) == search.completed_at
    assert previous_execution_model_view(context) == view
    assert receipts.model_dump_json() == original
    assert len(json.dumps(view, ensure_ascii=False, separators=(',', ':')).encode()) <= 900
