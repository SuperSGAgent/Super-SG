"""Same-query read progress survives a soft edit; it never reuses source fit."""
from uuid import UUID

from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine, inventory  # noqa: F401

from api.domain.candidate_discovery import DiscoveryHistory, discovery_identity
from api.domain.conversation_agent import ConversationContext, SearchHomes
from api.domain.preferences import PreferenceState, PreferenceValue
from api.services.conversation_tools import ConversationTools


def test_owned_continuation_advances_source_detail_coverage_but_retains_internal_baseline(inventory):  # noqa: F811
    state = PreferenceState(values=(PreferenceValue(field='rental_mode', value='whole_unit',
        strength='hard', source_message_id='original', evidence_text='整租'),))
    with Session(inventory) as session:
        old = ConversationTools(ConversationContext(preferences=state), message='先看现有房源', message_id='old')
        first = old.execute(SearchHomes(tool='listings.search'), session=session)
        read = tuple(UUID(item['listing_id']) for item in first['listings'])
        assert len(read) == 12
        history = DiscoveryHistory(preference_identity=discovery_identity(state),
            catalog_revision=first['catalog_revision'], detailed_listing_ids=read)
        changed = PreferenceState(values=(*state.values, PreferenceValue(field='commute.max_minutes',
            value=47, strength='soft', source_message_id='continuation', evidence_text='47分钟只是偏好')))
        tools = ConversationTools(ConversationContext(preferences=changed, discovery_history=(history,),
            historical_candidate_refs=({'listing_id': str(read[0]), 'previously_selected': 'true'},)),
            message='47分钟只是偏好，条件不变，请继续比较房间条件。', message_id='continuation')
        page = tools.execute(SearchHomes(tool='listings.search'), session=session)
        assert tools.comparison_continuation and not tools.discovery_advance
        assert len(page['listings']) == 12
        assert not set(read) & {UUID(item['listing_id']) for item in page['listings']}
        assert read[0] in {row.listing_id for row in tools.search_result.listings}
        assert not tools.fresh_discovery_ids  # Unlike explicit-more, keep the old current eligibility pool.
        assert len(tools.search_result.listings) == 60 and not tools.route_refs
        stale = history.model_copy(update={'catalog_revision': 'different-catalog'})
        fenced = ConversationTools(ConversationContext(preferences=changed, discovery_history=(stale,)),
            message='继续比较。', message_id='fenced')
        assert fenced.execute(SearchHomes(tool='listings.search'), session=session)['model_page_offset'] == 0
