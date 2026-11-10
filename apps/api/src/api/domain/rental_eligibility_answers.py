"""Closed answers to a preceding owned rental question, never free-text extraction."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EligibilityAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    topic: Literal["occupant_gender", "occupants", "cooking", "landlord_resident", "visitors", "overnight_visitors", "pets", "tenant_qualification", "smoking"]
    value: str | None = None
    status: Literal["answered", "declined"]
    quote: str = Field(min_length=1, max_length=500)
    question_signature: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def valid_closed_value(self):
        if self.status == "declined":
            if self.value is not None:
                raise ValueError("DECLINED_ELIGIBILITY_HAS_NO_VALUE")
            return self
        allowed = {"occupant_gender": {"male", "female"}, "occupants": {"1", "2"},
            "cooking": {"normal", "light", "none"}, "landlord_resident": {"accept_restriction", "refuse_restriction"},
            "visitors": {"accept_restriction", "refuse_restriction"}, "overnight_visitors": {"accept_restriction", "refuse_restriction"},
            "pets": {"has_pets", "no_pets"}, "smoking": {"no_smoking", "smokes"}, "tenant_qualification": set()}
        if self.value not in allowed[self.topic]:
            raise ValueError("ELIGIBILITY_VALUE_NOT_A_CLOSED_ANSWER")
        return self


_CHOICES = {
    "smoking": {"不吸烟": "no_smoking", "不抽烟": "no_smoking", "我不吸烟": "no_smoking", "我不抽烟": "no_smoking", "no": "no_smoking", "i don't smoke": "no_smoking", "吸烟": "smokes", "抽烟": "smokes", "我吸烟": "smokes", "我抽烟": "smokes", "yes": "smokes", "i smoke": "smokes"},
    "occupant_gender": {"男生": "male", "男性": "male", "male": "male", "女生": "female", "女性": "female", "female": "female"},
    "occupants": {"一个人": "1", "一人": "1", "1人": "1", "两个人": "2", "两人": "2", "2人": "2"},
    "cooking": {"正常做饭": "normal", "正常": "normal", "小煮": "light", "只需小煮": "light", "小煮就够": "light", "不需要做饭": "none", "不需要": "none", "不做饭": "none", "normal cooking": "normal", "light cooking": "light", "no cooking needed": "none"},
}
_ACCEPT = {"可以", "可以接受", "接受", "没关系", "不介意", "yes", "okay", "ok", "i accept", "that's fine"}
_REFUSE = {"不可以", "不接受", "不能接受", "介意", "no", "i don't accept", "not acceptable"}
_DECLINE = {"我不想透露性别", "不想透露性别", "我不愿透露性别", "我不想回答", "不回答", "不方便回答", "不想回答", "不愿透露", "先不回答", "prefer not to say", "prefer not to answer", "decline"}


def bind_eligibility_answer(message: str, *, topic: str, question_signature: str,
                            question_owned: bool) -> EligibilityAnswer | None:
    """Caller proves immediate prior owned question; exact response is evidence.

    Quotes, hypotheses, explanations and arbitrary yes/no text are not bound.
    This does not replace typed preference extraction or establish source facts.
    """
    if not question_owned or not re.fullmatch(r"[a-f0-9]{64}", question_signature) or topic not in {*_CHOICES, "landlord_resident", "visitors", "overnight_visitors", "pets", "tenant_qualification"}:
        return None
    normalized = message.strip().rstrip("。.!！").strip().casefold()
    if normalized in _DECLINE:
        return EligibilityAnswer(topic=topic, status="declined", quote=message,
            question_signature=question_signature)
    value = _CHOICES.get(topic, {}).get(normalized)
    if topic in {"landlord_resident", "visitors", "overnight_visitors"}:
        # The question asks acceptance of a stated restriction, NOT whether
        # visitors are allowed by the property. Preserve that distinction.
        value = "accept_restriction" if normalized in _ACCEPT else "refuse_restriction" if normalized in _REFUSE else None
    elif topic == "pets":
        value = "has_pets" if normalized in {"有", "有宠物", "会带", "会带宠物", "yes"} else "no_pets" if normalized in {"没有", "没有宠物", "不带", "不带宠物", "no"} else None
    # Never bind generic yes as race/nationality/relationship qualification.
    if value is None:
        return None
    return EligibilityAnswer(topic=topic, value=value, status="answered", quote=message,
        question_signature=question_signature)


def reduce_eligibility_answers(previous=(), answer: EligibilityAnswer | None = None,
                                *, message: str = "") -> tuple[EligibilityAnswer, ...]:
    """Pure active-fact reducer, called for every current owned-epoch turn."""
    from api.domain.rental_user_choices import (
        asserted_user_choice_topics,
        nonself_occupant_report,
    )
    role_changed = nonself_occupant_report(message) or bool(re.search(
        r"更正.{0,20}(?:入住|替|帮|不是我)|不是我(?:本人|自己)?(?:入住|住)|(?:替|帮|给)(?:妹妹|姐姐|哥哥|弟弟|朋友|家人).{0,8}(?:找|租|住)|入住(?:人|者)(?:改|换)|\b(?:not me|actual occupant (?:changed|is)|instead my (?:sister|brother|friend))\b",
        message, re.IGNORECASE) and not re.search(r"假设|如果|例如|比如|\b(?:if|suppose|example)\b|[?？]", message, re.IGNORECASE))
    asserted_topics = asserted_user_choice_topics((message,))
    by_topic = {item.topic: item for item in previous
                if item.topic not in asserted_topics
                and (not role_changed or item.topic not in {"occupant_gender", "occupants", "tenant_qualification", "pets", "smoking"})}
    if answer is not None:
        by_topic[answer.topic] = answer
    return tuple(by_topic.values())
