"""Business-neutral, immutable original-input read model and consent guard."""
import hashlib
import json
import re
from datetime import datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class PendingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_message_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    reported_at: AwareDatetime
    accepted_values_fingerprint: str
    source_sequence: int
    expected_revision: int


def values_fingerprint(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True,default=str).encode()).hexdigest()


def validate_adoption(pending: PendingInput | None, *, source_id, confirmation, message, revision, values, now: datetime):
    if (pending is None or source_id != pending.source_message_id
            or revision != pending.expected_revision
            or values_fingerprint(values) != pending.accepted_values_fingerprint
            or not 0 <= (now-pending.reported_at).total_seconds() <= 86400):
        raise ValueError("RECOVERY.STALE_OR_UNOWNED_INPUT")
    # This is a tool precondition, not an intent router. A model must explicitly
    # select recovery; mixed corrections/negation must use the normal update.
    if confirmation != message.strip() or not re.fullmatch(
        r"(?:(?:请)?(?:继续|接着处理|继续处理|重试|再试一次)|(?:please\s+)?(?:continue|resume|retry))[.!。！]?", confirmation, re.IGNORECASE):
        raise ValueError("RECOVERY.EXPLICIT_CONTINUATION_REQUIRED")
    return pending
