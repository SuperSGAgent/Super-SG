from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.domain.user_auth import GuestClaimResult
from api.persistence.models import GuestAccountClaim, UserTask


class GuestClaimConflictError(RuntimeError):
    pass


class GuestAccountService:
    def __init__(self, session: Session):
        self.session = session

    def claim(self, *, guest_user_id: str, account_user_id: str) -> GuestClaimResult:
        if guest_user_id == account_user_id:
            result = self.session.execute(
                update(UserTask)
                .where(UserTask.user_id == account_user_id, UserTask.is_guest.is_(True))
                .values(is_guest=False, retention_expires_at=None)
            )
            return GuestClaimResult(
                guest_user_id=guest_user_id,
                account_user_id=account_user_id,
                task_count=result.rowcount or 0,
                claimed_at=datetime.now(UTC),
            )

        existing = self.session.scalar(
            select(GuestAccountClaim)
            .where(GuestAccountClaim.guest_user_id == guest_user_id)
            .with_for_update()
        )
        if existing is not None:
            if existing.account_user_id != account_user_id:
                raise GuestClaimConflictError
            return GuestClaimResult(
                guest_user_id=existing.guest_user_id,
                account_user_id=existing.account_user_id,
                task_count=existing.task_count,
                claimed_at=existing.created_at,
                replayed=True,
            )

        claim = GuestAccountClaim(
            guest_user_id=guest_user_id,
            account_user_id=account_user_id,
            actor_user_id=account_user_id,
            task_count=0,
        )
        try:
            with self.session.begin_nested():
                self.session.add(claim)
                self.session.flush()
        except IntegrityError:
            existing = self.session.scalar(
                select(GuestAccountClaim)
                .where(GuestAccountClaim.guest_user_id == guest_user_id)
                .with_for_update()
            )
            if existing is None or existing.account_user_id != account_user_id:
                raise GuestClaimConflictError
            return GuestClaimResult(
                guest_user_id=existing.guest_user_id,
                account_user_id=existing.account_user_id,
                task_count=existing.task_count,
                claimed_at=existing.created_at,
                replayed=True,
            )

        result = self.session.execute(
            update(UserTask)
            .where(UserTask.user_id == guest_user_id, UserTask.is_guest.is_(True))
            .values(
                user_id=account_user_id,
                is_guest=False,
                retention_expires_at=None,
            )
        )
        claim.task_count = result.rowcount or 0
        self.session.flush()
        self.session.refresh(claim)
        return GuestClaimResult(
            guest_user_id=claim.guest_user_id,
            account_user_id=claim.account_user_id,
            task_count=claim.task_count,
            claimed_at=claim.created_at,
        )


def purge_expired_guest_tasks(session: Session, *, limit: int = 100) -> int:
    ids = session.scalars(
        select(UserTask.id)
        .where(
            UserTask.is_guest.is_(True),
            UserTask.retention_expires_at < datetime.now(UTC),
        )
        .order_by(UserTask.retention_expires_at, UserTask.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    if not ids:
        return 0
    return session.execute(delete(UserTask).where(UserTask.id.in_(ids))).rowcount or 0
