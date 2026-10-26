"""Actual PostgreSQL reads, no provider/model or serving-database writes."""
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine, inventory

from api.domain.conversation_agent import ConversationContext, ReadHome
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.search import ListingSearchRequest
from api.services.conversation_tools import ConversationTools
from api.services.search import search_listings

__all__ = ['engine', 'inventory']


def test_owned_historical_candidate_is_rechecked_and_changed_floor_cannot_be_bypassed(inventory):
    with Session(inventory) as s:
        first = search_listings(s, ListingSearchRequest(advisor_policy=True))
        key = first.listings[0].listing_id
        context = ConversationContext(preferences=PreferenceState(), historical_candidate_refs=[
            {'listing_id':str(key),'title':'historical observed candidate'}])
        t = ConversationTools(context, message='改成至少三间卧室', message_id='continuity')
        result = t.execute(ReadHome(tool='listings.detail', listing_id=key), session=s)
        assert result['listing']['listing_id'] == str(key)
        assert result['search_revalidation']['executed_criteria']['advisor_policy']
        t.execute(RentalNeedChanges(minimum_bedrooms=3).to_action(t.message))
        with pytest.raises(ValueError, match='LISTING_OUTSIDE_CURRENT_SEARCH'):
            t.execute(ReadHome(tool='listings.detail', listing_id=key), session=s)
        assert any(c.type=='minimum_bedroom_count' and c.target==3 for c in t.search_request.criteria)
        assert not t.original.values  # staging/read did not mutate persisted requirements


def test_unseen_id_cannot_auto_refresh_even_with_an_owned_historical_reference(inventory):
    with Session(inventory) as s:
        key = search_listings(s, ListingSearchRequest()).listings[0].listing_id
        t = ConversationTools(ConversationContext(preferences=PreferenceState(),
            historical_candidate_refs=[{'listing_id':str(key),'title':'prior'}]),
            message='查一下其他编号', message_id='unseen')
        with pytest.raises(ValueError, match='SEARCH_CURRENT_PREFERENCES_FIRST'):
            t.execute(ReadHome(tool='listings.detail', listing_id=uuid4()), session=s)
        assert t.search_result is None


def test_historical_source_read_is_bounded_and_new_discovery_restores_full_pool(inventory, monkeypatch):
    from api.domain.conversation_agent import AgentStep, SearchHomes
    from api.services.candidate_pool import assessment
    from api.services.selection_commutes import selected_comparison_call
    with Session(inventory) as s:
        full = search_listings(s, ListingSearchRequest(advisor_policy=True))
        keys = [row.listing_id for row in full.listings[:2]]
        t = ConversationTools(ConversationContext(preferences=PreferenceState(),
            historical_candidate_refs=[{'listing_id': str(k), 'title': 'owned old source'} for k in keys]),
            message='核对之前两套的原文', message_id='bounded-details', allow_commute=True)
        def unexpected(*a, **kw):
            raise AssertionError('Historical detail must not resolve a destination or scan the whole inventory')
        monkeypatch.setattr('api.services.conversation_tools.resolve_owned_locality', unexpected)
        captured = []
        from api.services import search
        original = search.load_candidate_evidence
        def observed(session, docs):
            captured.extend(d.listing_id for d in docs)
            return original(session, docs)
        monkeypatch.setattr(search, 'load_candidate_evidence', observed)
        for key in keys:
            detail = t.execute(ReadHome(tool='listings.detail', listing_id=key), session=s)
            assert detail['listing']['listing_id'] == str(key)
        assert set(captured) == set(keys) and len(captured) == 2
        assert t.search_is_partial and assessment(t) is None
        assert detail['catalog_revision']
        assert selected_comparison_call(AgentStep(action='answer', reply='原文核对', listing_ids=tuple(keys)), t) is None
        monkeypatch.setattr('api.services.conversation_tools.resolve_owned_locality', lambda *a, **kw: None)
        page = t.execute(SearchHomes(tool='listings.search'), session=s, explicit_selection=True)
        assert not t.search_is_partial and page['total'] == 60
        assert len(t.search_result.listings) == 60


def test_historical_source_read_cannot_restore_an_unpublished_listing(inventory):
    from api.persistence.models import ListingSearchDocument
    with Session(inventory) as s:
        key = search_listings(s, ListingSearchRequest()).listings[0].listing_id
        document = s.get(ListingSearchDocument, key)
        document.publication_status = 'draft'
        s.flush()
        t = ConversationTools(ConversationContext(preferences=PreferenceState(),
            historical_candidate_refs=[{'listing_id':str(key), 'title':'formerly published'}]),
            message='核对原文', message_id='unpublished')
        with pytest.raises(ValueError, match='LISTING_OUTSIDE_CURRENT_SEARCH'):
            t.execute(ReadHome(tool='listings.detail', listing_id=key), session=s)


def test_more_options_advances_actual_detail_ids_without_reusing_old_facts(inventory):
    from api.domain.candidate_discovery import DiscoveryHistory
    from api.domain.conversation_agent import SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.preferences import PreferenceValue
    with Session(inventory) as s:
        state = PreferenceState(values=(PreferenceValue(field='rental_mode', value='whole_unit',
            strength='hard', source_message_id='u', evidence_text='整租'),))
        first = ConversationTools(ConversationContext(preferences=state), message='先看房源', message_id='initial')
        page = first.execute(SearchHomes(tool='listings.search'), session=s)
        previous = tuple(UUID(x['listing_id']) for x in page['listings'])
        assert len(previous) == 12
        history = DiscoveryHistory(preference_identity=state_identity(state),
            catalog_revision=page['catalog_revision'], detailed_listing_ids=previous)
        next_tools = ConversationTools(ConversationContext(preferences=state, discovery_history=(history,),
            historical_candidate_refs=tuple({"listing_id":str(i),"previously_selected":"true"} for i in previous)),
            message='还有其他的吗，不要重复', message_id='next')
        new_page = next_tools.execute(SearchHomes(tool='listings.search'), session=s)
        assert new_page['model_page_offset'] == 12, (next_tools.discovery_advance,
            state_identity(next_tools.state), history.preference_identity,
            page['catalog_revision'], new_page['catalog_revision'], len(previous),
            len(next_tools.discovery_history))
        assert previous and not set(previous) & {UUID(x['listing_id']) for x in new_page['listings']}
        assert not next_tools.route_refs  # Coverage is not a route-fact cache.
        changed = PreferenceState(values=(*state.values, PreferenceValue(field='priority', value='price',
            strength='soft', source_message_id='u', evidence_text='省钱优先')))
        changed_tools = ConversationTools(ConversationContext(preferences=changed, discovery_history=(history,),
            historical_candidate_refs=tuple({"listing_id":str(i),"previously_selected":"true"} for i in previous)),
            message='还有其他的吗', message_id='changed')
        changed_page = changed_tools.execute(SearchHomes(tool='listings.search'), session=s)
        assert changed_page['previously_read_candidates'] == 12
        assert not set(previous) & {UUID(x['listing_id']) for x in changed_page['listings']}
        hard_changed = changed.model_copy(update={'values': (*changed.values,
            PreferenceValue(field='budget.max_monthly_sgd', value=1400, strength='hard',
                source_message_id='u', evidence_text='1400以内'))})
        changed_tools = ConversationTools(ConversationContext(preferences=hard_changed, discovery_history=(history,)),
            message='还有其他的吗', message_id='changed-hard')
        assert changed_tools.execute(SearchHomes(tool='listings.search'), session=s)['previously_read_candidates'] == 0


def test_discovery_history_is_catalog_fenced_even_without_changed_needs(inventory):
    from api.domain.candidate_discovery import DiscoveryHistory
    from api.domain.conversation_agent import SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.preferences import PreferenceValue
    state = PreferenceState(values=(PreferenceValue(field='rental_mode', value='whole_unit',
        strength='hard', source_message_id='u', evidence_text='整租'),))
    with Session(inventory) as s:
        prior = ConversationTools(ConversationContext(preferences=state), message='先看', message_id='old')
        page = prior.execute(SearchHomes(tool='listings.search'), session=s)
        assert len(page['listings']) == 12
        stale = DiscoveryHistory(preference_identity=state_identity(state), catalog_revision='different-catalog',
            detailed_listing_ids=tuple(UUID(x['listing_id']) for x in page['listings']))
        new = ConversationTools(ConversationContext(preferences=state, discovery_history=(stale,)),
            message='还有其他的吗', message_id='new')
        assert new.execute(SearchHomes(tool='listings.search'), session=s)['model_page_offset'] == 0
