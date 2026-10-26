"""Rental-owned minimum intake; presentation labels do not authorize matching."""
from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict

from api.domain.preferences import PreferenceField as F

PRICE_FIELDS = {F.BUDGET_MAX_MONTHLY_SGD, F.BUDGET_TARGET_MONTHLY_SGD, F.TWO_OCCUPANT_BUDGET}


class RentalReadiness(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    ready: bool
    explicit_browsing: bool
    missing_fields: tuple[F, ...]
    instruction: str


def explicit_ad_browsing(message: str) -> bool:
    """Narrow current browse consent, not a need/intent keyword classifier.

    A generic request for suitable homes is NOT consent to ignore suitability.
    """
    if re.search(r"不要|不想|别给|別給|不要只|not\s|don't|do not", message, re.IGNORECASE):
        return False
    return bool(re.search(
        r"先(?:随便|隨便)?(?:看看|看下|看一些|看[几一两][个条]|看|浏览|瀏覽)(?:现有|現有)?(?:广告|廣告)|"
        r"先(?:看看|浏览|瀏覽)(?:现有|現有|全部|所有)(?:房源|库存|庫存)|"
        r"(?:预算|預算|人数|人數).{0,6}(?:不限制|不限|未定|没定).{0,12}(?:先看|浏览|瀏覽)|"
        r"(?:just|only)\s+(?:browse|show\s+(?:some\s+)?(?:ads|advertisements|examples))|"
        r"open[- ]budget\s+(?:preview|examples)", message, re.IGNORECASE))


def rental_readiness(state, message="") -> RentalReadiness:
    values = {v.field: v.value for v in state.values}
    answered = {a.field for a in state.consultation.acknowledgements
                if a.status in {"flexible", "declined"}}
    missing = []
    if not (PRICE_FIELDS & values.keys() or PRICE_FIELDS & answered):
        missing.append(F.BUDGET_MAX_MONTHLY_SGD)
    if (F.HOUSEHOLD_OCCUPANTS not in values and F.HOUSEHOLD_OCCUPANTS not in answered
            and values.get(F.TWO_OCCUPANTS_REQUIRED) is not True):
        missing.append(F.HOUSEHOLD_OCCUPANTS)
    browsing = explicit_ad_browsing(message)
    return RentalReadiness(ready=not missing, explicit_browsing=browsing,
        missing_fields=tuple(missing), instruction=(
            "Personalized matching needs budget and party size, or their explicit flexibility. "
            "Ask only the missing material field, not all preferences or an exact building. "
            "An intent=preview label does not waive intake or destination/route work. "
            "Explicit ad browsing may show source-bound examples without claiming suitability."))


def intake_reply(policy, *, chinese=True):
    if policy.missing_fields and policy.missing_fields[0] == F.BUDGET_MAX_MONTHLY_SGD:
        return "你每月租金预算大概多少新币？如果还没确定，也可以先说一个范围。" if chinese else "What monthly rental budget should I use? A rough range is fine."
    return "你打算几个人入住？我会按对应人数的房租和入住限制来比较。" if chinese else "How many people will be moving in? I will compare prices and occupancy rules for that party size."
