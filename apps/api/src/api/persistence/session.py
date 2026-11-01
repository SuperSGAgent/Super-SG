from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session, sessionmaker

from api.config import settings
from api.persistence.connection_pool import create_bounded_engine


def _remaining_checkout_seconds():
    # Composition root injects execution policy; the generic pool knows no
    # rental/task/provider rules and does not import business services.
    from api.services.comparison_deadline import current_deadline
    deadline = current_deadline()
    return deadline.remaining() if deadline else None


def _checkout_stopped():
    from api.services.comparison_deadline import ComparisonStopped
    raise ComparisonStopped("database_checkout_deadline")


engine = create_bounded_engine(settings.DATABASE_URL,
    remaining=_remaining_checkout_seconds, stopped=_checkout_stopped)
SessionFactory = sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    with SessionFactory.begin() as session:
        yield session
