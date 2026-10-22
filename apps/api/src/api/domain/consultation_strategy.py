"""Closed, evidence-bound alternatives to questionnaire-only consultation."""

from __future__ import annotations

import re

from api.domain.preferences import PreferenceField as F
from api.domain.rental_advisor import AdvisorQuestion, english


def needs_rental_intent(state, packet):
    context = "\n".join((*packet.recent_user_messages, packet.current_message))
    return (
        not any(v.field == F.RENTAL_MODE for v in state.values)
        and not any(
            a.field == F.RENTAL_MODE for a in state.consultation.acknowledgements
        )
        and not re.search(r"租|rent|lease", context, re.IGNORECASE)
        and bool(set(packet.information_topics) & {'pet_permission'})
    )


def question_choices(state, options, plan, packet):
    pending = {p.field for p in state.pending_clarifications}
    unavailable = {v.field for v in state.values} | {
        a.field for a in state.consultation.acknowledgements
    }
    asked = {
        (q.field, q.context_signature) for q in state.consultation.question_history
    }
    choices = {q.field: q for q in (*options.questions, *plan.questions)}
    if plan.questions and plan.questions[0].field == F.PRIORITY:
        choices = {F.PRIORITY: plan.questions[0]}
    choices = {
        f: q
        for f, q in choices.items()
        if (f not in unavailable or f in pending)
        and (f, plan.signature) not in asked
        and (not pending or f in pending)
    }
    is_en = english(packet.current_message)
    for item in state.pending_clarifications:
        if (
            item.field == F.BUDGET_MAX_MONTHLY_SGD
            and item.field in choices
            and re.search(r"\d{3,6}\s*(?:到|至|[-–~])\s*\d{3,6}", item.evidence_text)
        ):
            choices[item.field] = AdvisorQuestion(
                field=item.field,
                question="Your budget range is retained. Is its upper end a firm ceiling or a flexible target?"
                if is_en
                else "你给出的预算区间已保留；区间上端是不可超过的上限，还是可商量的目标？",
                reason="We will not turn a range into a hard cap without your instruction."
                if is_en
                else "不需要重报预算，只确认筛选强度，不擅自把区间改成硬上限。",
            )
    context = "\n".join((*packet.recent_user_messages, packet.current_message))
    if F.LOCATION_AREA in choices and re.search(
        r"绿线|东西线|green line|east.?west line", context, re.IGNORECASE
    ):
        choices[F.LOCATION_AREA] = AdvisorQuestion(
            field=F.LOCATION_AREA,
            question="You have specified a rail corridor. Which stations or regular destinations within it matter most?"
            if is_en
            else "你已给出地铁线路范围；沿这条线，更优先哪些站点，或平时经常去哪里？",
            reason="Clarify within the stated scope rather than restarting the location question."
            if is_en
            else "是在已给范围内缩小选择，不是要求重新提供区域。",
        )
    if needs_rental_intent(state, packet):
        choices[F.RENTAL_MODE] = AdvisorQuestion(
            field=F.RENTAL_MODE,
            question="Are you looking to rent? Super currently helps with rental searches."
            if is_en
            else "你是在找可租的公寓吗？Super 当前主要协助租房，先不替你假定是租还是买。",
            reason="Confirm the task before applying rental screening."
            if is_en
            else "先确认任务意图，再使用租赁筛选。",
        )
    return choices


def information_advice(packet):
    is_en = english(packet.current_message)
    text = []
    if "noise" in packet.information_topics:
        text.append(
            "The view, floor or facing alone does not verify noise at a specific unit. Check the actual environment during a relevant viewing period; no measured noise evidence is available here."
            if is_en
            else "景观、朝向或楼层本身不能证明具体单位安静。目前没有该单位的实测噪音证据，应核对实际环境，并在相关时段现场感受；我不能保证具体噪音水平。"
        )
    if "costs" in packet.information_topics:
        text.append(
            "The advertised rent alone does not establish included bills. Check the listing and proposed agreement for utilities, internet and maintenance costs, separating recurring costs from one-off payments; missing terms remain unverified."
            if is_en
            else "仅凭广告月租不能确认包不包水电。应核对具体广告和拟签条款中的水电、网络及维护费，区分每月支出与一次性款项；没有写明的项目仍待核实。这不是把包水电设成你的硬要求。"
        )
    if "cooking_permission" in packet.information_topics:
        text.append(
            "An advertisement that does not state cooking rules cannot establish permission. Check the specific unit and landlord's rules; permission is unverified, not automatically your hard requirement."
            if is_en else
            "广告没写明做饭规则，就不能确定这套房允许做饭。需要核对具体单位和屋主规则，目前仍待核实；这不会自动变成你的硬筛选要求。"
        )
    if "pet_permission" in packet.information_topics:
        text.append(
            "Pet-friendly wording does not establish permission for your pets at a particular unit. Check the actual landlord and applicable management rules for the number, size and breed; permission has not been confirmed."
            if is_en
            else "“宠物友好”不等于这套单位已经同意接纳你的宠物。需核对具体房东及适用的管理规则，明确数量、体型和品种；目前没有取得该单位的明确许可。"
        )
    return " ".join(text)


def context_detail_note(packet):
    if not packet.unprojected_details:
        return ""
    quotes = "；".join(packet.unprojected_details)[:600]
    return (
        f" Additional user details retained but not automatically screened or verified: {quotes}."
        if english(packet.current_message)
        else f" 原话补充仍保留，但尚未自动筛选或核实：{quotes}。"
    )


def proximity_question(state, packet):
    """One material question for a stated nearby destination, never a mode form."""
    if any(v.field == F.COMMUTE_MAX_MINUTES for v in state.values) or any(a.field == F.COMMUTE_MAX_MINUTES for a in state.consultation.acknowledgements):
        return None
    near = any(re.search(r"(?:靠近|near).{0,32}(?:学校|公司|school|office|NUS|NTU|SMU|SUTD|SIT|SUSS)|(?:学校|公司|NUS|NTU|SMU|SUTD|SIT|SUSS).{0,8}(?:附近|旁边|周边)", quote, re.IGNORECASE) and not re.search(r"不用靠近|不需要靠近|不必靠近|不要求靠近|not need.{0,10}near", quote, re.IGNORECASE) for quote in packet.unprojected_details)
    anchors = [str(v.value) for v in state.values if v.field in {F.DESTINATION_SCHOOL,F.DESTINATION_WORKPLACE}]
    if not near or len(anchors) != 1:
        return None
    is_en = english(packet.current_message)
    return AdvisorQuestion(field=F.COMMUTE_MAX_MINUTES,
        question=f"About how many minutes would you like to take to reach {anchors[0]}? An approximate target is enough; no route settings are needed." if is_en else f"到{anchors[0]}希望大约多少分钟内？给个大致目标就好，不用选择交通方式或路线细节。",
        reason="Nearby has not been measured for these listings; a price match alone is not a nearby match." if is_en else "目前还没核实这些房源离学校或公司的距离，不能把仅符合价格的房源当成附近房源。")
