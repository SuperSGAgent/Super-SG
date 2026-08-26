from types import SimpleNamespace
from unittest.mock import MagicMock, call
from uuid import uuid4

import pytest

from api.domain.shortlist import ShortlistAddRequest
from api.persistence.models import Listing
from api.services.shortlist import ListingNotFoundError, ShortlistService


def _listing(
    *, listing_id=None, status: str | None = "active"
) -> MagicMock:
    listing = MagicMock(spec=Listing)
    listing.id = listing_id or uuid4()
    listing.status = status
    return listing


def _shortlist_entry(
    *,
    user_id,
    listing_id,
    listing_status: str | None = "active",
) -> SimpleNamespace:
    listing = SimpleNamespace(id=listing_id, status=listing_status)
    return SimpleNamespace(
        id=uuid4(),
        user_id=user_id,
        listing_id=listing_id,
        listing=listing,
    )


class FakeSession:
    def __init__(self) -> None:
        self.scalar_results: list = []
        self.get_results: dict = {}
        self.added: list = []
        self.committed = False
        self.rolled_back = False

    def scalar(self, statement):
        if self.scalar_results:
            return self.scalar_results.pop(0)
        return None

    def get(self, model, ident):
        return self.get_results.get(ident)

    def add(self, entity):
        self.added.append(entity)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def flush(self):
        pass


class TestShortlistServiceAdd:
    def test_add_returns_saved_active_item(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()
        listing = _listing(listing_id=listing_id, status="active")
        entry = _shortlist_entry(
            user_id=user_id,
            listing_id=listing_id,
            listing_status="active",
        )

        session = FakeSession()
        session.scalar_results = [listing, entry]

        service = ShortlistService(session)  # type: ignore[arg-type]
        request = ShortlistAddRequest(listing_id=listing_id)

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mock_repo.add.return_value = entry
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            result = service.add(user_id, request)

        assert result.listing_id == listing_id
        assert result.saved is True
        assert result.is_active is True

    def test_add_raises_for_unknown_listing(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()
        session = FakeSession()
        session.scalar_results = [None]

        service = ShortlistService(session)  # type: ignore[arg-type]
        request = ShortlistAddRequest(listing_id=listing_id)

        with pytest.raises(ListingNotFoundError):
            service.add(user_id, request)

    def test_add_marks_unavailable_listing(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()
        listing = _listing(listing_id=listing_id, status="unavailable")
        entry = _shortlist_entry(
            user_id=user_id,
            listing_id=listing_id,
            listing_status="unavailable",
        )

        session = FakeSession()
        session.scalar_results = [listing, entry]

        service = ShortlistService(session)  # type: ignore[arg-type]
        request = ShortlistAddRequest(listing_id=listing_id)

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mock_repo.add.return_value = entry
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            result = service.add(user_id, request)

        assert result.is_active is False

    def test_add_delegates_to_repository_with_correct_ids(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()
        listing = _listing(listing_id=listing_id)
        entry = _shortlist_entry(
            user_id=user_id, listing_id=listing_id
        )

        session = FakeSession()
        session.scalar_results = [listing, entry]

        service = ShortlistService(session)  # type: ignore[arg-type]
        request = ShortlistAddRequest(listing_id=listing_id)

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mock_repo.add.return_value = entry
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            service.add(user_id, request)

            mock_repo.add.assert_called_once_with(
                user_id=user_id, listing_id=listing_id
            )


class TestShortlistServiceRemove:
    def test_remove_returns_unsaved_item(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()
        listing = _listing(listing_id=listing_id, status="active")

        session = FakeSession()
        session.get_results = {listing_id: listing}

        service = ShortlistService(session)  # type: ignore[arg-type]

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            result = service.remove(user_id, listing_id)

        assert result.listing_id == listing_id
        assert result.saved is False
        assert result.is_active is True
        mock_repo.remove.assert_called_once_with(
            user_id=user_id, listing_id=listing_id
        )

    def test_remove_is_idempotent_when_listing_missing(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()

        session = FakeSession()
        session.get_results = {}

        service = ShortlistService(session)  # type: ignore[arg-type]

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            result = service.remove(user_id, listing_id)

        assert result.listing_id == listing_id
        assert result.saved is False
        assert result.is_active is None
        mock_repo.remove.assert_called_once()

    def test_remove_reports_inactive_status(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()
        listing = _listing(listing_id=listing_id, status="unavailable")

        session = FakeSession()
        session.get_results = {listing_id: listing}

        service = ShortlistService(session)  # type: ignore[arg-type]

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            result = service.remove(user_id, listing_id)

        assert result.is_active is False


class TestShortlistServiceList:
    def test_list_returns_empty_for_no_entries(self) -> None:
        user_id = uuid4()
        session = FakeSession()

        service = ShortlistService(session)  # type: ignore[arg-type]

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mock_repo.list_for_user.return_value = []
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            result = service.list_for_user(user_id)

        assert result.items == ()
        mock_repo.list_for_user.assert_called_once_with(user_id)

    def test_list_returns_items_for_user(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()
        entry = _shortlist_entry(
            user_id=user_id, listing_id=listing_id, listing_status="active"
        )

        session = FakeSession()

        service = ShortlistService(session)  # type: ignore[arg-type]

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mock_repo.list_for_user.return_value = [entry]
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            result = service.list_for_user(user_id)

        assert len(result.items) == 1
        assert result.items[0].listing_id == listing_id
        assert result.items[0].saved is True
        assert result.items[0].is_active is True

    def test_list_represents_inactive_listing(self) -> None:
        user_id = uuid4()
        listing_id = uuid4()
        entry = _shortlist_entry(
            user_id=user_id,
            listing_id=listing_id,
            listing_status="unavailable",
        )

        session = FakeSession()

        service = ShortlistService(session)  # type: ignore[arg-type]

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mock_repo.list_for_user.return_value = [entry]
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            result = service.list_for_user(user_id)

        assert result.items[0].is_active is False
        assert result.items[0].saved is True

    def test_list_scoped_to_user(self) -> None:
        user_a = uuid4()
        user_b = uuid4()
        session = FakeSession()

        service = ShortlistService(session)  # type: ignore[arg-type]

        with pytest.MonkeyPatch().context() as mp:
            mock_repo = MagicMock()
            mock_repo.list_for_user.return_value = []
            mp.setattr(
                "api.services.shortlist.ShortlistRepository",
                lambda _s: mock_repo,
            )
            service.list_for_user(user_a)
            service.list_for_user(user_b)

        calls = mock_repo.list_for_user.call_args_list
        assert calls[0] == call(user_a)
        assert calls[1] == call(user_b)
        assert user_a != user_b
