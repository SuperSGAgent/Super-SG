"""Rental-owned minimum intake; presentation labels do not authorize matching."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.domain.preferences import PreferenceField as F

PRICE_FIELDS = {F.BUDGET_MAX_MONTHLY_SGD, F.BUDGET_TARGET_MONTHLY_SGD, F.TWO_OCCUPANT_BUDGET}


class RentalReadiness(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    ready: bool
    explicit_browsing: bool
    missing_fields: tuple[F, ...]
    instruction: str


DESTINATION_FIELDS = (F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT)


class RentalInputRequirement(BaseModel):
    """Server-derived missing personal input, never a preference or permission."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["budget", "party", "destination", "refinement"]
    target_fields: tuple[F, ...]
    answer_mode: Literal["singleton", "any_of"]


class RentalDestinationClarification(BaseModel):
    """Observed endpoint uncertainty, separate from an absent renter need.

    This is a question projection only. An answer must still pass the ordinary
    current preference writer before it can continue the owned original goal.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["destination_refinement"] = "destination_refinement"
    reason: Literal["ambiguous", "not_found", "multiple"]
    target_fields: tuple[F, ...]
    answer_mode: Literal["any_of"] = "any_of"
    destinations: tuple[tuple[F, str], ...]
    candidate_addresses: tuple[str, ...] = ()


class RentalInputAssessment(RentalReadiness):
    requirements: tuple[RentalInputRequirement, ...]

    @property
    def next_requirement(self):
        return self.requirements[0] if self.requirements else None


def rental_input_assessment(state, message="", *, personal_comparison=False):
    core = rental_readiness(state, message)
    requirements = [RentalInputRequirement(
        kind="budget" if field == F.BUDGET_MAX_MONTHLY_SGD else "party",
        target_fields=(field,), answer_mode="singleton") for field in core.missing_fields]
    if personal_comparison and not any(value.field in DESTINATION_FIELDS for value in state.values):
        requirements.append(RentalInputRequirement(kind="destination", target_fields=DESTINATION_FIELDS,
            answer_mode="any_of"))
    return RentalInputAssessment(**{**core.model_dump(), "ready": not requirements,
        "missing_fields": tuple(field for requirement in requirements for field in requirement.target_fields)},
        requirements=tuple(requirements))


def requirement_answer_fields(requirement, *, accepted, current_values, current_acknowledgements=()):
    """Exact validated current answer subset; alternatives are not all required."""
    targets = tuple(field.value for field in requirement.target_fields)
    if requirement.answer_mode == "any_of":
        return tuple(field for field in targets if field in accepted and field in current_values)
    answered = set(current_values) | set(current_acknowledgements)
    return targets if set(targets) <= set(accepted) & answered else ()


def explicit_ad_browsing(message: str) -> bool:
    """Narrow current browse consent, not a need/intent keyword classifier.

    A generic request for suitable homes is NOT consent to ignore suitability.
    """
    # Consent applies to the requested ad-browsing clause, not every negation
    # elsewhere (e.g. “don't change my budget” or “not a recommendation”).
    # Hypothetical/quoted permissions are not authorization to browse now.
    # Quoted examples do not grant an action, and a conditional antecedent
    # carries across commas until a sentence boundary. A condition AFTER a
    # current request (“browse now, if suitable I'll decide later”) does not
    # revoke that earlier request.
    message = re.sub(r'''“[^”]*”|「[^」]*」|『[^』]*』|‘[^’]*’|"[^"\n]*"|(?<!\w)'[^'\n]*'(?!\w)''', '', message)
    clauses = re.split(r"([，,。；;！!？?\n])", message)
    flexible_scope = bool(re.search(
        r"(?:预算|預算|人数|人數).{0,6}(?:不限制|不限|未定|没定)", message))
    affirmative = False
    conditional = False
    for clause in clauses:
        if clause in {"。", "；", ";", "！", "!", "？", "?", "\n"}:
            conditional = False
            continue
        if re.search(r"假设|假如|如果|要是|以后|\b(?:if|suppose|hypothetically)\b", clause, re.IGNORECASE):
            conditional = True
        if conditional:
            continue
        # Source examples do not waive intake when the same current request
        # additionally demands personal suitability (including a later clause).
        # Negated fit demands, e.g. "don't judge whether suitable for me", are
        # precisely the nonpersonal source task and must remain allowed.
        personal_fit = re.compile(
            r"(?:适合|符合|匹配)(?:我|我们|我們)|"
            r"\b(?:match(?:es|ing)?|fit(?:s|ting)?|suitable\s+for)\s+(?:my|our|me|us)\b",
            re.IGNORECASE)
        for fit in personal_fit.finditer(clause):
            prefix = clause[:fit.start()]
            denied = re.search(
                r"(?:不要|不用|不必|无需|无须|别|別|勿|不是|不|not|don't|do not)\s*"
                r"(?:当作|当成|视为|在要|要|判断(?:是否|适不)?|要求|作为|考虑|"
                r"(?:assume|claim|judge|require|consider)(?:\s+whether)?|treat\s+as)?\s*$",
                prefix, re.IGNORECASE)
            if not denied:
                return False
        request = re.search(
        # Direct source-object requests need not contain the verb "browse".
        # Restrict the object to ads/examples: "show suitable homes" still
        # requires personal intake, while source quotations do not claim fit.
        r"(?:给我|給我|帮我|幫我)?(?:先)?(?:看看|看下|看|展示|列(?:出|举|舉)?|罗列|羅列|提供)"
        r"(?:(?:几|幾|一|两|兩|三)(?:条|條|则|則)|一些)?"
        r"(?:(?:现有|現有|已有|当前|當前|现在|現在|目前|实际|實際)(?:的)?)?(?:租房)?(?:广告|廣告)(?:例子|示例|原文)?|"
        r"\b(?:show|list|display|provide)(?:\s+me)?\s+"
        r"(?:(?:a\s+few|some|several|existing|current|rental)\s+)*(?:ads|advertisements)\b|"
        r"先(?:随便|隨便)?(?:看看|看下|看一些|看[几一两][个条]|看|浏览|瀏覽)(?:现有|現有)?(?:广告|廣告)|"
        r"(?:只是|仅|只|想|可以)?(?:浏览|瀏覽)(?:现有|現有)?(?:广告|廣告)(?:例子|示例)?|"
        r"先(?:看看|浏览|瀏覽)(?:现有|現有|全部|所有)(?:房源|库存|庫存)|"
        r"(?:预算|預算|人数|人數).{0,6}(?:不限制|不限|未定|没定).{0,12}(?:先看|浏览|瀏覽)|"
        r"(?:just|only)\s+(?:browse|show\s+(?:some\s+)?(?:ads|advertisements|examples))|"
        r"open[- ]budget\s+(?:preview|examples)", clause, re.IGNORECASE)
        if request is None and flexible_scope:
            request = re.search(r"先(?:看看|看下|看[几一两][个条])房源", clause)
        if request is None:
            continue
        if re.search(r"什么意思|是什么(?:意思)?|不是我的(?:请求|要求)|只是(?:例子|示例)|\b(?:means?|meaning)\b", clause[request.end():], re.IGNORECASE):
            continue
        if re.match(r"\s*(?:(?:that|which)\s+are\s+)?(?:suitable|matching)\s+(?:for\s+)?(?:me|us)\b|(?:中)?(?:适合|符合)(?:我|我们)",
                    clause[request.end():], re.IGNORECASE):
            return False
        prefix = clause[:request.start()]
        if re.search(r"(?:有人|朋友|他|她|他们|她们)(?:说|說)|(?:提到|举例|举个例子)|\b(?:what|when|someone|says?|said|meaning)\b", prefix, re.IGNORECASE):
            continue
        if (re.search(r"不要|不想|别|別|不是|并非|不需要|无需|无须|不用|不允许|禁止|not\b|don't|do not|never\b", prefix, re.IGNORECASE)
                or re.search(r"(?:不|没|未|勿)(?:再|要|必)?\s*$", prefix)):
            return False
        # A source browse request cannot authorize personalized suitability by
        # appearing as a quoted example of what the user did not request.
        if re.search(r"不是.{0,10}(?:浏览|瀏覽|广告|廣告)", clause):
            return False
        affirmative = True
    return affirmative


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
    requirement = getattr(policy, "next_requirement", None)
    if requirement is not None and requirement.kind == "destination":
        return ("你平时需要去哪个学校、工作地点或常去的地方？我会按这个目的地比较通勤。" if chinese else
            "Which school, workplace or frequently visited place should I use to compare your commute?")
    if policy.missing_fields and policy.missing_fields[0] == F.BUDGET_MAX_MONTHLY_SGD:
        return "你每月租金预算大概多少新币？如果还没确定，也可以先说一个范围。" if chinese else "What monthly rental budget should I use? A rough range is fine."
    return "你打算几个人入住？我会按对应人数的房租和入住限制来比较。" if chinese else "How many people will be moving in? I will compare prices and occupancy rules for that party size."
