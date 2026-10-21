"""Bounded, read-only user context; never a source of verified property facts."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict


class ConsultationPacket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = "consultation-context-v1"
    authority: str = "user_reports_only_not_verified_listing_facts"
    current_message: str
    recent_user_messages: tuple[str, ...]
    information_topics: tuple[str, ...]
    unprojected_details: tuple[str, ...]


def consultation_packet(message: str, history=()) -> ConsultationPacket:
    # Assistant guesses must never be laundered into user requirements. The
    # owner service supplies only this task's persisted six-turn history.
    users = tuple(
        m["content"][:2000]
        for m in history[-12:]
        if m.get("role") == "user" and isinstance(m.get("content"), str)
    )[-6:]
    topics = []
    if re.search(r"噪音|吵|noise|noisy|quiet", message, re.IGNORECASE):
        topics.append("noise")
    if re.search(
        r"水电|费用|账单|收费|utilities|bills|fees|included", message, re.IGNORECASE
    ) and re.search(
        r"吗|么|是否|哪些|多少|\?|？|\b(?:does|do|is|are|what|which|how)\b",
        message,
        re.IGNORECASE,
    ):
        topics.append("costs")
    if re.search(
        r"宠物|猫|狗|犬|pets?|cats?|dogs?", message, re.IGNORECASE
    ) and re.search(
        r"吗|么|是否|哪些|能否|接受|友好|pet.friendly|allow|accept",
        message,
        re.IGNORECASE,
    ):
        topics.append("pet_permission")
    details = []
    # These are quoted concerns, not newly invented preference fields. Keep the
    # latest mention of each topic, including cancellation/uncertainty wording.
    for pattern in (
        r"[一二两三四五六七八九十0-9]+\s*(?:卫|浴室)|bathrooms?",
        r"大型犬|大狗|金毛|哈士奇|large.{0,12}(?:dog|breed)|husky|golden",
        r"书房|study|噪音|noise|noisy|quiet",
        r"预算.{0,35}[0-9]+\s*(?:到|至|[-–~])\s*[0-9]+|budget.{0,25}[0-9]+\s*[-–]\s*[0-9]+",
    ):
        for text in reversed((*users, message[:4000])):
            clauses = [
                c.strip()
                for c in re.split(r"[，,。；;\n]", text)
                if re.search(pattern, c, re.IGNORECASE)
            ]
            if clauses:
                details.extend(c[:240] for c in clauses[:2])
                break
    return ConsultationPacket(
        current_message=message[:4000],
        recent_user_messages=users,
        information_topics=tuple(topics),
        unprojected_details=tuple(dict.fromkeys(details))[:6],
    )
