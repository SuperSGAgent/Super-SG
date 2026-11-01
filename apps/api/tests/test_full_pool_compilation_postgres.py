"""Same complete source evidence with one internal compilation, not shallow recall."""
import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine, inventory

from api.domain.search import ListingSearchRequest
from api.services.search import SearchCursorError, search_listings

__all__ = ['engine', 'inventory']


@pytest.mark.parametrize('advisor', [False, True])
def test_internal_complete_pool_equals_every_public_page_with_fewer_queries(inventory, advisor):
    request = ListingSearchRequest(limit=7, advisor_policy=advisor, soft_locations=('大巴窑',))
    statements = []
    def count(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)
    event.listen(inventory, 'before_cursor_execute', count)
    try:
        with Session(inventory) as session:
            pages, rows, cursor = 0, [], None
            while True:
                page = search_listings(session, request.model_copy(update={'cursor': cursor}))
                pages += 1
                rows.extend(page.listings)
                cursor = page.next_cursor
                if cursor is None:
                    break
            paged_queries = len(statements)
            statements.clear()
            complete = search_listings(session, request, _all_candidates=True)
            full_queries = len(statements)
        assert pages > 1 and len(rows) == 60
        assert complete.listings == tuple(rows)
        assert complete.next_cursor is None and complete.total == len(rows)
        # Source/catalog evidence must match; read-time observations legitimately
        # differ between successive compilations, not facts or candidate order.
        assert complete.projection.model_dump(exclude={'measured_at'}) == page.projection.model_dump(exclude={'measured_at'})
        assert complete.projection.measured_at >= page.projection.measured_at
        assert complete.hard_failure_summary == page.hard_failure_summary
        assert full_queries < paged_queries
        with Session(inventory) as public_session:
            assert len(search_listings(public_session, request).listings) == 7
    finally:
        event.remove(inventory, 'before_cursor_execute', count)


def test_internal_pool_preserves_owned_subset_exclusions_and_cannot_reinterpret_cursor(inventory):
    request = ListingSearchRequest(limit=7)
    with Session(inventory) as session:
        first = search_listings(session, request)
        ids = tuple(row.listing_id for row in search_listings(session, request, _all_candidates=True).listings[:15])
        complete = search_listings(session, request, only_listing_ids=ids,
            excluded_listing_ids=ids[:2], _all_candidates=True)
        assert {r.listing_id for r in complete.listings} == set(ids[2:])
        assert '_all_candidates' not in ListingSearchRequest.model_fields
        with pytest.raises(SearchCursorError, match='page cursor'):
            search_listings(session, request.model_copy(update={'cursor': first.next_cursor}), _all_candidates=True)
