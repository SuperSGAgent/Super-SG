"""Rental-owned receipts rendered only from an independently validated delta."""
from api.domain.conversation_agent import AgentStep
from api.services.rental_preferences import project_constraints


def has_saved_delta(tools):
    return bool(tools.patch.operations or tools.patch.acknowledgements or tools.profile)


def requirement_receipt(tools, *, incomplete=False):
    fields={o.field.value for o in tools.patch.operations}
    changed=[c for c in project_constraints(tools.state) if c.get("field") in fields]
    names = {
        "rental_mode": {"shared": "合租（租房间）", "whole_unit": "整租", "any": "不限"},
        "rental.privacy": {"private_room": "独享房间", "shared_room": "与人同住一间房", "bedspace": "床位", "any": "不限"},
    }
    labels=[f'{c["label"]}：{names.get(c["field"], {}).get(c["value"], c["value"])}' for c in changed]
    removed=[o.field.value for o in tools.patch.operations if o.op=="remove"]
    text="已记下："+"；".join(labels)+"。" if labels else "需求调整已保存。" if removed or tools.patch.acknowledgements else "你的原有需求保持不变。"
    if incomplete:
        text+="房源对比这次未能完成；你可以说“继续”，已保存的条件不会丢失。"
    else:
        text+="其余条件保持不变。"
    return AgentStep(action="answer",intent="advise",reply=text)
