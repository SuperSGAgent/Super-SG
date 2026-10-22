"""One meaning for boolean preference strength in chat and requirement cards."""


def boolean_preference_display(field, value: bool, strength, *, english=False):
    names = {
        "landlord_resident.accepted": ("接受屋主同住", "Landlord co-residence"),
        "private_bathroom.required": ("独立卫生间", "Private bathroom"),
        "cooking.required": ("允许做饭", "Cooking permission"),
        "utilities_included.required": ("包含水电", "Utilities included"),
        "two_occupants.required": ("双人入住许可", "Two occupants allowed"),
    }
    if field not in names:
        return None
    label = names[field][1 if english else 0]
    soft = strength == "soft"
    if field == "landlord_resident.accepted":
        text = ("acceptable, not required" if english else "可接受，并非必须") if value else (
            ("prefer to avoid" if soft else "not acceptable") if english else
            ("倾向避免（可商量）" if soft else "不能接受（硬条件）")
        )
    elif not value:
        text = "not required" if english else "不作要求"
    else:
        text = ("preferred, negotiable" if soft else "required") if english else (
            "优先考虑（可商量）" if soft else "必须满足"
        )
    return label, text
