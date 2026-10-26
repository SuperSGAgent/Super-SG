from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session
from test_advisor_routes_postgres import case, engine

from api.domain.conversation_agent import LookupPlace
from api.domain.workflows import TOOL_REGISTRY
from api.enrichment.domain import AddressCandidate, AddressResolution
from api.enrichment.providers import AddressProviderError
from api.services.dynamic_places import (
    DynamicPlaceLookup,
    OwnedPlaceLookup,
    compatible_expansion,
    record_place,
)

__all__ = ['case', 'engine']


def point(name='UNIVERSITY TOWN AUDITORIUM',lat=1.304):
    c=AddressCandidate(address='1 COLLEGE ROAD '+name, building=name,latitude=lat,longitude=103.774)
    return AddressResolution(query_text=c.address,standardized_address=c.address,latitude=c.latitude,
        longitude=c.longitude,precision='building',ambiguous=False,candidates=[c],provider_version='common-elastic-v2')


@pytest.mark.parametrize('raw,expanded,valid',[
    ('uTown','University Town',True),('KTPH','Khoo Teck Puat Hospital',True),
    ('uTown','NUS University Hall',False),('uTown','Orchard MRT',False),
    ('10 Orchard Road','Orchard',False),('NUS SOC','NUS',False),
])
def test_generic_expansion_keeps_identity(raw,expanded,valid):
    assert compatible_expansion(raw,expanded) is valid


def test_unregistered_name_can_expand_and_resolve_without_a_catalog_patch():
    calls=[];good=point('KHOO TECK PUAT HOSPITAL')
    def resolve(q):
        calls.append(q)
        return good if q=='Khoo Teck Puat Hospital' else AddressResolution(query_text=q,precision='unresolved',ambiguous=False)
    r=DynamicPlaceLookup(SimpleNamespace(resolve=resolve),('Orchard MRT','Khoo Teck Puat Hospital')).resolve('KTPH')
    assert r.latitude==good.latitude and r.query_text=='KTPH'
    assert calls==['KTPH','Khoo Teck Puat Hospital']


def test_complex_reference_is_reverified_and_different_places_stay_ambiguous():
    a=point('UTOWN AUDITORIUM 1');b=point('UTOWN AUDITORIUM 2')
    broad=AddressResolution(query_text='uTown',precision='area',ambiguous=True,candidates=[b.candidates[0],a.candidates[0]])
    calls=[]
    def resolve(q):
        calls.append(q);return broad if q=='uTown' else a
    r=DynamicPlaceLookup(SimpleNamespace(resolve=resolve)).resolve('uTown')
    assert r.latitude==a.latitude and calls==['uTown',a.standardized_address]
    far=b.candidates[0].model_copy(update={'latitude':1.4})
    rejected=DynamicPlaceLookup(SimpleNamespace(resolve=lambda q:broad.model_copy(update={'candidates':[a.candidates[0],far]}))).resolve('uTown')
    assert rejected.latitude is None and rejected.ambiguous


def test_one_incidental_name_or_partial_postal_result_is_not_an_entity():
    broad=AddressResolution(query_text='Town',precision='area',ambiguous=True,candidates=[point('UNIVERSITY TOWN').candidates[0]])
    assert DynamicPlaceLookup(SimpleNamespace(resolve=lambda q:broad)).resolve('Town').latitude is None
    with pytest.raises(AddressProviderError):
        DynamicPlaceLookup(SimpleNamespace(resolve=lambda q:(_ for _ in ()).throw(AddressProviderError()))).resolve('uTown')


def test_tool_transport_and_workflow_share_bounded_expansions():
    call=LookupPlace(tool='places.lookup',query='KTPH',search_queries=['Khoo Teck Puat Hospital'])
    model=TOOL_REGISTRY['places.lookup'].parameters_model
    assert model.model_validate(call.model_dump(exclude={'tool'})).search_queries==call.search_queries
    with pytest.raises(ValueError):
        LookupPlace(tool='places.lookup',query='KTPH',search_queries=['x'*121])


@pytest.mark.parametrize('raw,child', [('NUS UTown', 'UTown'),
    ('NUS University Town', 'University Town'),
    ('National University of Singapore University Town', 'University Town')])
def test_contextual_name_requires_child_address_and_independent_parent_nearness(raw, child):
    from api.domain.campus_references import NUS_QUERY
    good = point(child.upper() + ' (LECTURE HALL)')
    generic = point(child.upper())
    broad = AddressResolution(query_text=child, precision='area', ambiguous=True,
        candidates=[generic.candidates[0], good.candidates[0]])
    calls = []
    def resolve(q):
        calls.append(q)
        if q == child:
            return broad
        if q in (good.standardized_address, NUS_QUERY):
            return good
        return AddressResolution(query_text=q, precision='unresolved', ambiguous=False)
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve))
    result = lookup.resolve(raw)
    assert result.latitude == good.latitude and result.query_text == raw
    assert calls == [raw, child, good.standardized_address, NUS_QUERY]
    assert len(lookup.attempts) <= 4


def test_contextual_child_cannot_select_a_different_place_or_strip_precise_address():
    from api.domain.campus_references import NUS_QUERY
    good = point('UTOWN AUDITORIUM 1')
    broad = AddressResolution(query_text='UTown', precision='area', ambiguous=True,
        candidates=[good.candidates[0]])
    def resolve(q):
        if q == 'UTown':
            return broad
        if q == good.standardized_address:
            return good
        if q == NUS_QUERY:
            return point('DIFFERENT CAMPUS', lat=1.45)
        return AddressResolution(query_text=q, precision='unresolved', ambiguous=False)
    assert DynamicPlaceLookup(SimpleNamespace(resolve=resolve)).resolve('NUS UTown').latitude is None
    from api.services.dynamic_places import contextual_child
    assert contextual_child('NUS 21 Lower Kent Ridge Road 119077') is None
    assert compatible_expansion('NUS UTown', 'NUS University Town')
    assert not compatible_expansion('NUS UTown', 'SMU University Town')


def test_trusted_reference_is_owned_and_expired_or_foreign_cannot_be_reused(case):
    db,user,task=case.engine,case.owner,case.task_id
    from api.persistence.models import OwnedProviderResult
    OwnedProviderResult.__table__.create(db,checkfirst=True)
    with Session(db) as s:
        ref=record_place(s,user_id=user,task_id=task,revision=1,raw='uTown',resolution=point().model_copy(update={'query_text':'uTown'}))
        s.commit();identity=ref
        from api.persistence.models import OwnedProviderResult
        from api.services.commutes import CommuteNotFoundError
        ref=s.get(OwnedProviderResult,identity)
        calls=[];missing=AddressResolution(query_text='uTown',precision='unresolved',ambiguous=False)
        p=SimpleNamespace(resolve=lambda q:calls.append(q) or missing)
        lookup=OwnedPlaceLookup(s,user_id=user,task_id=task,provider=p)
        assert lookup.resolve('uTown').latitude is not None and not calls
        assert lookup.resolve('different place').latitude is None and calls==['different place']
        with pytest.raises(CommuteNotFoundError):
            OwnedPlaceLookup(s,user_id='foreign',task_id=task,provider=p).resolve('uTown')
        ref.payload={"bad":"corrupt"};s.commit()
        assert lookup.resolve('uTown').latitude is None
        expiry=ref.expires_at
        assert record_place(s,user_id=user,task_id=task,revision=1,raw='uTown',
            resolution=point().model_copy(update={'query_text':'uTown'}))==identity
        s.commit();s.refresh(ref)
        assert ref.expires_at==expiry and lookup.resolve('uTown').latitude is not None
        ref.expires_at=datetime.now(UTC)-timedelta(seconds=1);s.commit()
        assert lookup.resolve('uTown').latitude is None
        assert record_place(s,user_id=user,task_id=task,revision=1,raw='bad',resolution=missing) is None
        assert s.get(type(ref),identity) is not None


def test_destination_entry_uses_generic_resolution_without_model_tool_choice():
    from api.services.location_references import DestinationReferenceLookup
    a=point('UTOWN AUDITORIUM 1')
    broad=AddressResolution(query_text='uTown',precision='area',ambiguous=True,candidates=[a.candidates[0]])
    result=DestinationReferenceLookup(SimpleNamespace(resolve=lambda q:broad if q=='uTown' else a)).resolve('uTown')
    assert result.latitude==a.latitude and result.query_text=='uTown'


def test_confirmed_destination_wins_over_older_alias_cache(case):
    from api.persistence.models import OwnedProviderResult
    from api.services.commutes import CommuteService
    OwnedProviderResult.__table__.create(case.engine,checkfirst=True)
    with Session(case.engine)as s:
        cached=point().model_copy(update={"query_text":"uTown"})
        record_place(s,user_id=case.owner,task_id=case.task_id,revision=1,raw="uTown",resolution=cached)
        chosen=point('UTOWN CHOSEN BUILDING',lat=1.306).model_copy(update={"query_text":"uTown"})
        row=CommuteService(s).resolve_destination(user_id=case.owner,task_id=case.task_id,
            preference_revision=1,kind="custom",raw_text="uTown",provider=SimpleNamespace(resolve=lambda q:chosen))
        row.confirmed_by_user=True;s.commit()
        result=OwnedPlaceLookup(s,user_id=case.owner,task_id=case.task_id,
            provider=SimpleNamespace(resolve=lambda q:None)).resolve('uTown')
        assert result.latitude==chosen.latitude and result.standardized_address==chosen.standardized_address


def test_generic_location_resolver_has_no_rental_search_dependency():
    import ast
    import inspect

    import api.services.dynamic_places as module
    tree=ast.parse(inspect.getsource(module))
    imports=[node.module or ''for node in ast.walk(tree)if isinstance(node,ast.ImportFrom)]
    assert not any('rental'in name or 'search'in name or 'candidate_pool'in name for name in imports)


def test_registered_lookup_commits_owned_reference_across_real_tool_sessions(case):
    from api.domain.conversation_agent import ConversationContext
    from api.domain.preferences import PreferenceState
    from api.domain.search import ListingSearchRequest
    from api.persistence.models import OwnedProviderResult, UserTask
    from api.services.conversation_tools import ConversationTools
    from api.services.search_locality import resolve_owned_locality

    OwnedProviderResult.__table__.create(case.engine, checkfirst=True)
    good = point('KHOO TECK PUAT HOSPITAL')
    def resolve(q):
        if q == 'Khoo Teck Puat Hospital':
            return good
        return AddressResolution(query_text=q, precision='unresolved', ambiguous=False)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState(revision=1)),
        message='KTPH', message_id='cross-session', user_id=case.owner, task_id=case.task_id)
    with Session(case.engine) as s:
        before = s.get(UserTask, case.task_id).preference_state
        result = tools.execute(LookupPlace(tool='places.lookup', query='KTPH',
            search_queries=('Khoo Teck Puat Hospital',)), session=s,
            provider=SimpleNamespace(resolve=resolve))
        assert result['resolution_status'] == 'resolved_reference'
    with Session(case.engine) as s:
        def never(q):
            raise AssertionError('A separate search session must reuse the verified place, not lose it')
        locality = resolve_owned_locality(s, ListingSearchRequest(destination_anchors=('KTPH',)),
            user_id=case.owner, task_id=case.task_id, preference_revision=1,
            provider=SimpleNamespace(resolve=never))
        assert locality.reference_address == good.standardized_address
        assert s.get(UserTask, case.task_id).preference_state == before
    assert tools.state == PreferenceState(revision=1)


def test_verified_model_expansion_is_reusable_under_literal_saved_goal_in_next_session(case):
    from api.domain.conversation_agent import ConversationContext
    from api.domain.preferences import PreferenceState
    from api.persistence.models import OwnedProviderResult
    from api.services.conversation_tools import ConversationTools

    OwnedProviderResult.__table__.create(case.engine, checkfirst=True)
    from test_rental_constraint_fidelity import preference
    state=PreferenceState(revision=1,values=(preference('destination.school','NUS医学院'),))
    tools=ConversationTools(ConversationContext(preferences=state),message='请继续比较',
        message_id='expansion-session',user_id=case.owner,task_id=case.task_id)
    good=point('YONG LOO LIN SCHOOL OF MEDICINE')
    with Session(case.engine) as s:
        result=tools.execute(LookupPlace(tool='places.lookup',query='NUS Yong Loo Lin School of Medicine'),
            session=s,provider=SimpleNamespace(resolve=lambda q:good))
        assert result['resolution_status']=='resolved_reference'
    with Session(case.engine) as s:
        def never(q):raise AssertionError('Verified translation should not be lost across tools')
        resolved=OwnedPlaceLookup(s,user_id=case.owner,task_id=case.task_id,
            provider=SimpleNamespace(resolve=never)).resolve('NUS医学院')
        assert resolved.query_text=='NUS医学院' and resolved.standardized_address==good.standardized_address
    assert tools.state==state


def test_transient_literal_failure_can_try_admitted_expansion_without_more_attempts():
    from api.enrichment.providers import AddressProviderAuthenticationError
    calls = []
    def resolve(q):
        calls.append(q)
        if q == 'KTPH':
            raise AddressProviderError('ReadTimeout')
        return point('KHOO TECK PUAT HOSPITAL')
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), ('Khoo Teck Puat Hospital',))
    result = lookup.resolve('KTPH')
    assert result.latitude is not None and calls == lookup.attempts
    assert calls == ['KTPH', 'Khoo Teck Puat Hospital']
    calls.clear()
    def unauthenticated(q):
        calls.append(q)
        raise AddressProviderAuthenticationError
    with pytest.raises(AddressProviderAuthenticationError):
        DynamicPlaceLookup(SimpleNamespace(resolve=unauthenticated), ('Khoo Teck Puat Hospital',)).resolve('KTPH')
    assert calls == ['KTPH']
