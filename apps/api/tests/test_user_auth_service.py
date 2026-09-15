from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from api.persistence.models import GuestAccountClaim
from api.services.user_auth import (
    GuestAccountService,
    GuestClaimConflictError,
    purge_expired_guest_tasks,
)


def test_claim_is_idempotent_for_the_same_account() -> None:
    now = datetime.now(UTC)
    existing = GuestAccountClaim(
        guest_user_id="guest",
        account_user_id="account",
        actor_user_id="account",
        task_count=3,
        created_at=now,
    )
    session = MagicMock(spec=Session)
    session.scalar.return_value = existing
    result = GuestAccountService(session).claim(
        guest_user_id="guest", account_user_id="account"
    )
    assert result.replayed is True
    assert result.task_count == 3
    session.execute.assert_not_called()


def test_claim_rejects_reuse_for_another_account() -> None:
    session = MagicMock(spec=Session)
    session.scalar.return_value = GuestAccountClaim(
        guest_user_id="guest",
        account_user_id="first-account",
        actor_user_id="first-account",
        task_count=1,
    )
    with pytest.raises(GuestClaimConflictError):
        GuestAccountService(session).claim(
            guest_user_id="guest", account_user_id="second-account"
        )


def test_new_claim_flushes_the_transferred_task_count_before_refresh() -> None:
    now = datetime.now(UTC)
    session = MagicMock(spec=Session)
    session.scalar.return_value = None
    session.execute.return_value.rowcount = 2

    def refresh(claim: GuestAccountClaim) -> None:
        claim.created_at = now

    session.refresh.side_effect = refresh
    result = GuestAccountService(session).claim(
        guest_user_id="guest", account_user_id="account"
    )

    assert result.task_count == 2
    assert session.flush.call_count == 2
    session.refresh.assert_called_once()


def test_expired_guest_cleanup_is_bounded() -> None:
    session = MagicMock(spec=Session)
    session.scalars.return_value.all.return_value = [uuid4(), uuid4()]
    session.execute.return_value.rowcount = 2
    assert purge_expired_guest_tasks(session, limit=2) == 2
    statement = session.scalars.call_args.args[0]
    assert "retention_expires_at" in str(statement)
    assert "LIMIT" in str(statement)
