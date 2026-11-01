"""Rental-owned receipts rendered only from an independently validated delta."""
from api.commute.answer_contracts import TravelReference
from api.domain.conversation_agent import AgentStep
from api.domain.conversation_language import chinese_response
from api.services.rental_preferences import project_constraints


def has_saved_delta(tools):
    return bool(tools.patch.operations or tools.patch.acknowledgements or tools.profile)


def requirement_receipt(tools, *, incomplete=False):
    fields={o.field.value for o in tools.patch.operations}
    changed=[c for c in project_constraints(tools.state) if c.get("field") in fields]
    commute = next((v for v in tools.state.values if v.field.value == "commute.max_minutes"), None)
    goal_text = None
    if not chinese_response(tools):
        # Render accepted raw values, never a model-created requirement summary.
        labels = {
            "budget.max_monthly_sgd": "Maximum monthly rent (SGD)",
            "budget.target_monthly_sgd": "Target monthly rent (SGD)",
            "household.occupants": "Occupants", "destination.school": "School",
            "destination.workplace": "Workplace", "location.area": "Area",
            "commute.max_minutes": "Maximum commute (minutes)",
            "rental_mode": "Rental mode", "rental.privacy": "Room privacy",
            "policy.visitors": "Visitors", "policy.cooking": "Cooking",
        }
        # Unknown display labels may themselves be Chinese projections. Keep the
        # receipt truthful and language-consistent without exposing field keys.
        accepted = {v.field.value: v.value for v in tools.state.values}
        known = []
        for c in changed:
            if c['field'] == 'commute.max_minutes' and commute is not None:
                label = 'Commute preference' if commute.strength.value == 'soft' else 'Maximum commute'
                goal_text = f'{label}: {commute.value:g} minutes'
                known.append(goal_text)
            elif c['field'] in labels:
                known.append(f'{labels[c["field"]]}: {accepted[c["field"]]}')
        text = "Saved: " + "; ".join(known) + "." if known else (
            "Your requirement changes have been saved." if has_saved_delta(tools)
            else "Your existing requirements are unchanged.")
        text += (" The listing comparison is incomplete; you can say ‘continue’. Your saved requirements are retained."
                 if incomplete else " Other requirements are unchanged.")
        return _receipt_answer(text, commute=commute, goal_text=goal_text)
    names = {
        "policy.visitors": {"required": "需要接待访客", "not_required": "不带访客", "flexible": "无特别要求"},
        "rental_mode": {"shared": "合租（租房间）", "whole_unit": "整租", "any": "不限"},
        "rental.privacy": {"private_room": "独享房间", "shared_room": "与人同住一间房", "bedspace": "床位", "any": "不限"},
    }
    labels = []
    for c in changed:
        if c['field'] == 'commute.max_minutes' and commute is not None:
            label = '通勤偏好' if commute.strength.value == 'soft' else '通勤上限'
            goal_text = f'{label}：{commute.value:g}分钟'
            labels.append(goal_text)
        else:
            labels.append(f'{c["label"]}：{names.get(c["field"], {}).get(c["value"], c["value"])}')
    removed=[o.field.value for o in tools.patch.operations if o.op=="remove"]
    text="已记下："+"；".join(labels)+"。" if labels else "需求调整已保存。" if removed or tools.patch.acknowledgements else "你的原有需求保持不变。"
    if incomplete:
        text+="房源对比这次未能完成；你可以说“继续”，已保存的条件不会丢失。"
    else:
        text+="其余条件保持不变。"
    return _receipt_answer(text, commute=commute, goal_text=goal_text)


def _receipt_answer(text, *, commute, goal_text):
    refs = ()
    if goal_text is not None:
        start = text.index(goal_text)
        refs = (TravelReference(kind='user_goal', text=goal_text, minutes=commute.value,
            reply_start=start, reply_end=start + len(goal_text)),)
    return AgentStep(action="answer", intent="advise", reply=text, travel_references=refs)
