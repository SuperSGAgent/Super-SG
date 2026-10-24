"""Public progress describes execution, never model reasoning or partial facts."""
from typing import Literal

from pydantic import BaseModel


class ConversationProgress(BaseModel):
    stage: Literal["starting", "understanding", "retrieving", "checking_travel", "validating", "ready", "failed"]
