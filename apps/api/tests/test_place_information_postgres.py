"""Actual request + PG evidence for bounded place lookup, failure and replay."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from test_rental_chat_malformed_fallback import AUDIENCE, ISSUER, KEY, USER_ID, _token
from test_rental_chat_malformed_fallback import (
    postgres_engine as existing_postgres_engine,
)
from test_semantic_reconciliation import apply_text

from api.config import settings
from api.domain.search import ListingSearchResult
from api.enrichment.domain import AddressCandidate, AddressResolution
from api.enrichment.providers import AddressProviderError, OneMapAddressProvider
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.llm.releases import environment_release
from api.main import app
from api.persistence.models import RentalWorkflowToolRun, UserTask
from api.routes import rental_chat
from api.services import rental_advisor


@pytest.fixture(scope='module')
def postgres_engine():
    yield from existing_postgres_engine.__wrapped__()


@pytest.mark.parametrize('mode', ['ambiguous', 'unique', 'unavailable'])
def test_place_question_preempts_slots_and_replay_never_requeries(postgres_engine, monkeypatch, mode):
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    tid = uuid4()
    state, _ = apply_text('我在SMU上学')
    with factory.begin() as session:
        session.add(UserTask(id=tid,user_id=USER_ID,task_type='find_home',status='active',title='SPEC065 synthetic',state={},revision=1,preference_state=state.model_dump(mode='json'),preference_revision=state.revision,conversation_turn_sequence=0))

    class Runtime:
        def __init__(self, _release):
            pass
        def generate_structured(self, **kwargs):
            raise LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE)

    calls = []
    def lookup(self, query):
        calls.append(query)
        if mode == 'unavailable':
            raise AddressProviderError('unavailable')
        return AddressResolution(query_text=query,precision='area' if mode=='ambiguous' else 'building',ambiguous=mode=='ambiguous',candidates=[AddressCandidate(address='40 STAMFORD ROAD SMU CONNEXION',latitude=1.29,longitude=103.84)])

    for name,value in {'JWT_TRUSTED_ISSUER':ISSUER,'JWT_TRUSTED_AUDIENCE':AUDIENCE,'JWT_SIGNATURE_ALGORITHM':'HS256','JWT_VERIFICATION_KEY':KEY,'LISTING_SEARCH_PERMISSION':'listing:search'}.items():
        monkeypatch.setattr(settings,name,value)
    monkeypatch.setattr(rental_chat,'SessionFactory',factory)
    monkeypatch.setattr(rental_chat,'AgentRuntime',Runtime)
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',lambda *a,**k:SimpleNamespace(served=environment_release(),rollout_id=None,mode=None,shadow=None))
    monkeypatch.setattr(rental_advisor,'search_listings',lambda *a,**k:ListingSearchResult(rule_set_version='m05-search-v1',total=0,listings=()))
    monkeypatch.setattr(OneMapAddressProvider,'resolve',lookup)
    client=TestClient(app)
    request={'task_id':str(tid),'message':'你知道SMU在哪里吗','client_message_id':'place-'+str(uuid4()),'base_preference_revision':state.revision}
    response=client.post('/api/v1/rental-chat',headers={'Authorization':'Bearer '+_token()},json=request)
    assert response.status_code==200,response.text
    body=response.json()
    assert body['advisor']['action']=='advise' and not body['advisor']['questions']
    assert ('未能核实' if mode=='unavailable' else '40 STAMFORD ROAD') in body['reply']
    assert '还没有完全转成' not in body['reply']
    assert calls==['SINGAPORE MANAGEMENT UNIVERSITY']
    with factory() as session:
        tools=list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.task_id==tid,RentalWorkflowToolRun.tool_name=='places.lookup')))
        assert len(tools)==1 and tools[0].status==('failed' if mode=='unavailable' else 'succeeded')
        if mode=='unavailable':
            assert tools[0].error_code==AddressProviderError.code
    replay=client.post('/api/v1/rental-chat',headers={'Authorization':'Bearer '+_token()},json=request)
    assert replay.status_code==200 and replay.json()['replayed'] and replay.json()['reply']==body['reply']
    assert calls==['SINGAPORE MANAGEMENT UNIVERSITY']
