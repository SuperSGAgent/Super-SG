from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AuthModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionProfile(AuthModel):
    user_id: str
    is_guest: bool
    can_save_history: bool
    permissions: tuple[str, ...] = ()


class GuestClaimResult(AuthModel):
    guest_user_id: str
    account_user_id: str
    task_count: int = Field(ge=0)
    claimed_at: datetime
    replayed: bool = False
