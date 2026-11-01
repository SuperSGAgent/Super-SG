"""Read-only evidence about prior execution, never execution or source access."""
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class PreviousPlaceReceipt(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    query: str
    user_address: str | None = None
    verified_address: str
    provider: Literal['onemap'] = 'onemap'
    identity_scope: Literal['campus_and_address', 'institution_and_address', 'public_reference']
    campus_label: Literal['provider_named', 'user_reported', 'not_established']
    observed_at: AwareDatetime
    expires_at: AwareDatetime
    read_at: AwareDatetime
    reference_only: Literal[True] = True
    assumption: str | None = None


class PreviousSearchReceipt(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    completed_at: AwareDatetime
    returned_details: int = Field(ge=0)
    displayed: int = Field(ge=0)
    confirmed_matches: int = Field(ge=0)
    current_stock_or_fit: Literal[False] = False


class PreviousExecutionReceipts(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    authority: Literal['prior_execution_not_current_calls_matches_or_source_access'] = 'prior_execution_not_current_calls_matches_or_source_access'
    place: PreviousPlaceReceipt
    search: PreviousSearchReceipt | None = None
