"""Disclosed reference scenarios are service assumptions, not renter preferences."""

from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field

from api.commute.advisor_domain import AdvisorRouteProgress, AdvisorRouteRequest
from api.commute.domain import CommuteModel
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState
from api.enrichment.domain import AddressCandidate

DESTINATION_FIELDS = {
    F.DESTINATION_FREQUENT,
    F.DESTINATION_SCHOOL,
    F.DESTINATION_WORKPLACE,
}
DISCLOSURE = "参考估算；未指定方式时采用公共交通，未提供时段时采用下一个工作日早上08:30（新加坡时间），不是实时保证。只估算所示目的地；其他常去地点尚未比较。"


class CommuteEstimateRequest(CommuteModel):
    task_id: UUID
    preference_revision: int = Field(ge=0)
    feedback_revision: int = Field(default=0, ge=0)
    client_request_id: UUID
    destination_text: str | None = Field(default=None, min_length=2, max_length=500)


class EstimateDestination(CommuteModel):
    id: UUID
    raw_text: str
    standardized_address: str | None
    ambiguous: bool
    candidates: tuple[AddressCandidate, ...]


class CommuteEstimateResponse(CommuteModel):
    status: Literal[
        "needs_destination",
        "needs_minutes",
        "needs_primary_destination",
        "needs_confirmation",
        "unsupported",
        "unavailable",
        "queued",
    ]
    message: str
    destination_options: tuple[str, ...] = ()
    destination: EstimateDestination | None = None
    batch: AdvisorRouteProgress | None = None


def reference_departure(now: datetime) -> datetime:
    """Stable next weekday, never a browser-local or past time."""
    local = now.astimezone(ZoneInfo("Asia/Singapore"))
    day = local.date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return datetime.combine(
        day, datetime.min.time(), ZoneInfo("Asia/Singapore")
    ).replace(hour=8, minute=30)


def recurring_departure(schedule, now):
    """Choose a future sample date for the user's routine, not a saved user date."""
    local = now.astimezone(ZoneInfo(schedule["timezone"]))
    hour, minute = map(int, schedule["local_time"].split(":"))
    for offset in range(8):
        day = local.date() + timedelta(days=offset)
        candidate = datetime.combine(day, datetime.min.time(), local.tzinfo).replace(hour=hour, minute=minute)
        if day.isoweekday() in schedule["weekdays"] and candidate > local:
            return candidate
    raise ValueError("ROUTE.INVALID_RECURRING_SCHEDULE")


def scenario_disclosure(state, scenario):
    values = {v.field: v.value for v in state.values}
    return (f"参考估算；方式为{scenario.mode.value}，本次按{scenario.travel_at.isoformat()}出发查询。"
            + ("查询日期是根据固定周计划选择的样本日，不是租客指定日期。" if F.COMMUTE_RECURRING_SCHEDULE in values else
               "未提供时段，采用下一个工作日08:30的服务假设。" if F.COMMUTE_TIME_WINDOW not in values else "采用用户指定的时刻。")
            + "不是实时保证；只估算所示参考端点，不保证住宅门口通勤或当前可租。")


def estimate_scenario(
    state: PreferenceState,
    request: CommuteEstimateRequest,
    destination_id: UUID,
    *,
    now: datetime,
) -> AdvisorRouteRequest | None:
    values = {v.field: v.value for v in state.values}
    mode = values.get(F.COMMUTE_MODE, "public_transport")
    from api.commute.capabilities import route_capabilities
    if not route_capabilities(state)["requested_scenario_supported"]:
        return None
    window = values.get(F.COMMUTE_TIME_WINDOW)
    recurring = values.get(F.COMMUTE_RECURRING_SCHEDULE)
    travel_at = (
        datetime.fromisoformat(window["start"]) if window else recurring_departure(recurring, now) if recurring else reference_departure(now)
    )
    # Ranges need a multi-scenario comparison, not a fabricated one-point proof.
    if window and window.get("end"):
        return None
    return AdvisorRouteRequest(
        **request.model_dump(exclude={"destination_text"}),
        destination_id=destination_id,
        mode="transit" if mode == "public_transport" else "walk",
        time_semantics="depart_at",
        travel_at=travel_at,
        max_walk_distance_m=2000,
        max_transfers=3,
        estimate_basis="explicit"
        if (window or recurring) and F.COMMUTE_MODE in values
        else "reference_weekday",
    )
