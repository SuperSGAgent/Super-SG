from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from api.domain.preferences import MemoryOrigin, PreferenceState
from api.domain.renter_memory import (
    DURABLE_FIELDS,
    ForgetRequest,
    MemoryEntry,
    MemoryView,
    RememberRequest,
)
from api.persistence.models import RenterPreferenceMemory, UserTask


class MemoryConflictError(RuntimeError):
    pass


class MemorySourceNotFoundError(LookupError):
    pass


class MemorySourceInvalidError(ValueError):
    pass


class RenterMemoryService:
    def __init__(self, session: Session):
        self.session = session

    def _profile(self, user_id: str, *, lock: bool = False):
        if lock:
            # Retain the revision even after forgetting all entries. An old tab
            # must not recreate an empty profile at revision zero (ABA).
            self.session.execute(
                insert(RenterPreferenceMemory)
                .values(user_id=user_id, revision=0, entries={})
                .on_conflict_do_nothing(index_elements=["user_id"])
            )
        stmt = select(RenterPreferenceMemory).where(
            RenterPreferenceMemory.user_id == user_id
        )
        return self.session.scalar(stmt.with_for_update() if lock else stmt)

    def _source(self, user_id: str, task_id: UUID, *, lock: bool = False):
        stmt = select(UserTask).where(
            UserTask.id == task_id, UserTask.user_id == user_id
        )
        task = self.session.scalar(stmt.with_for_update() if lock else stmt)
        if task is None:
            raise MemorySourceNotFoundError
        if task.task_type != "find_home" or task.is_guest:
            raise MemorySourceInvalidError
        return task

    @staticmethod
    def _eligible(task: UserTask):
        state = PreferenceState.model_validate(task.preference_state or {})
        pending = {p.field for p in state.pending_clarifications}
        return tuple(
            v
            for v in state.values
            if v.field in DURABLE_FIELDS
            and v.field not in pending
            and v.source == "user_message"
            and v.evidence_span is not None
        )

    def view(self, user_id: str, task_id: UUID | None = None):
        profile = self._profile(user_id)
        task = self._source(user_id, task_id) if task_id else None
        return MemoryView(
            revision=profile.revision if profile else 0,
            entries=tuple(
                MemoryEntry.model_validate(v)
                for _, v in sorted((profile.entries if profile else {}).items())
            ),
            eligible=self._eligible(task) if task else (),
            source_preference_revision=task.preference_revision if task else None,
        )

    def remember(self, user_id: str, request: RememberRequest):
        # Consistent profile -> source-task lock order, also used by task seeding.
        profile = self._profile(user_id, lock=True)
        if profile.revision != request.expected_revision:
            raise MemoryConflictError
        task = self._source(user_id, request.task_id, lock=True)
        if task.preference_revision != request.expected_preference_revision:
            raise MemoryConflictError
        eligible = {v.field: v for v in self._eligible(task)}
        if not set(request.fields) <= eligible.keys():
            raise MemorySourceInvalidError
        entries = dict(profile.entries)
        for field in request.fields:
            entries[field.value] = MemoryEntry(
                preference=eligible[field],
                source_task_id=task.id,
                saved_at=datetime.now(UTC),
            ).model_dump(mode="json")
        profile.entries = entries
        profile.revision += 1
        self.session.flush()
        return self.view(user_id, task.id)

    def forget(self, user_id: str, request: ForgetRequest):
        profile = self._profile(user_id, lock=True)
        if profile.revision != request.expected_revision:
            raise MemoryConflictError
        profile.entries = {
            k: v for k, v in profile.entries.items() if k not in request.fields
        }
        profile.revision += 1
        self.session.flush()
        return self.view(user_id)

    def seed(self, user_id: str) -> PreferenceState:
        # Serialize against forget/save, so a stale in-flight create cannot read
        # forgotten data after the forget transaction commits.
        profile = self._profile(user_id, lock=True)
        values = []
        for data in profile.entries.values():
            entry = MemoryEntry.model_validate(data)
            if entry.preference.field not in DURABLE_FIELDS:
                continue
            values.append(
                entry.preference.model_copy(
                    update={
                        "source": "confirmed_memory",
                        "task_revision": 1,
                        "memory_origin": MemoryOrigin(
                            profile_revision=profile.revision,
                            source_task_id=str(entry.source_task_id),
                        ),
                    }
                )
            )
        return PreferenceState(
            revision=1 if values else 0,
            values=tuple(sorted(values, key=lambda v: v.field.value)),
        )
