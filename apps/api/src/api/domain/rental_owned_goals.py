"""Owned checkpoint pointers, never a second purpose or model permission."""
from pydantic import BaseModel, ConfigDict, Field


class OwnedQuestionRef(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    run_id: str
    turn_sequence: int = Field(ge=1)
    event_sequence: int = Field(ge=1)
    payload_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class CurrentAnswerActivation(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    run_id: str
    message_id: str
    epoch: int = Field(ge=0)
    base_revision: int = Field(ge=0)
    current_message_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    need_tool_run_id: str = ''
    eligibility_question_signature: str | None = None
    preference_identity: str
    answered_fields: tuple[str, ...]


class OwnedGoalContinuationRef(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    owner_id: str
    task_id: str
    epoch: int = Field(ge=0)
    run_id: str
    message_id: str
    turn_sequence: int = Field(ge=1)
    checkpoint_sequence: int = Field(ge=1)
    checkpoint_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    goal_index: int = Field(ge=0, le=7)
    goal_id: str = Field(pattern=r'^[0-9a-f]{64}$')
    question: OwnedQuestionRef | None = None
    activation: CurrentAnswerActivation | None = None
