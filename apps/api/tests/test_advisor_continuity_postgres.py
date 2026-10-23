"""Actual PostgreSQL reads, no provider/model or serving-database writes."""
from uuid import uuid4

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
