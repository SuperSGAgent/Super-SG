"""Bounded, read-only user context; never a source of verified property facts."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict

from api.domain.requirement_semantics import (
    is_place_location_query,
    is_property_query,
    requirement_clauses,
)

# Also used by the owned PostgreSQL history reader to retain the latest report
# for these topics beyond the six-turn conversational window.
CONTEXT_TOPIC_PATTERNS = (
    r"公园|跑步|运动场|park|running|sports field",
    r"超市|商场|医院|学校|NUS|NTU|SMU|SUTD|SIT|SUSS|supermarket|mall|hospital|school",
    r"在家办公|居家办公|work from home|work remotely",
    r"主人房|普通房|master room|common room",
    r"入住|搬入|mov(?:e|ing).?in|上旬|中旬|下旬",
    r"卫|浴室|bathroom",
    r"猫|狗|犬|pet|cat|dog|husky|golden",
    r"书房|study",
    r"噪音|吵|安静|noise|noisy|quiet",
    r"抽烟|吸烟|smok",
    r"夜班|白天.{0,6}睡|night shift|sleep",
    r"预算|budget|上限.{0,8}[0-9]{3}|最多.{0,8}[0-9]{3}|ceiling|cap",
    r"首选|偏好|prefer|备选|区域|地区|居住地点|area|location",
)


def model_preference_context(state):
    """Read-side preferences without server-internal rejected candidate IDs."""
    packet = state.model_dump(mode="json")
    from api.domain.feedback_context import feedback_context
    packet["consultation"].pop("listing_feedback", None)
    if state.consultation.listing_feedback.revision:
        packet["task_feedback"] = feedback_context(state)
    return packet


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
        for m in history[-18:]
        if m.get("role") == "user" and isinstance(m.get("content"), str)
    )[-12:]
    topics = []
    for topic, pattern in (
        ("noise", r"噪音|吵|安静|noise|noisy|quiet"),
        ("costs", r"水电|费用|账单|收费|utilities|bills|fees|included|electricity|internet|water|charges|costs"),
        ("pet_permission", r"宠物|猫|狗|犬|pets?|cats?|dogs?"),
        ("cooking_permission", r"做饭|煮饭|开火|cook|kitchen"),
    ):
        if any(re.search(pattern, clause, re.IGNORECASE) and is_property_query(clause, message)
               for clause in requirement_clauses(message)):
            topics.append(topic)
    details = []
    # These are quoted concerns, not newly invented preference fields. Keep the
    # latest mention of each topic, including cancellation/uncertainty wording.
    for topic, pattern in (
        (r"公园|跑步|运动场|park|running|sports field", r"公园|跑步|运动场|park|running|sports field"),
        (r"超市|商场|医院|学校|NUS|NTU|SMU|SUTD|SIT|SUSS|supermarket|mall|hospital|school", r"(?:附近|靠近|离).{0,12}(?:超市|商场|医院|学校)|(?:学校|school|NUS|NTU|SMU|SUTD|SIT|SUSS).{0,8}(?:附近|周边|nearby)|near.{0,20}(?:supermarket|mall|hospital|school)"),
        (r"在家办公|居家办公|work from home|work remotely", r"在家办公|居家办公|work from home|work remotely"),
        (r"主人房|普通房|master room|common room", r"主人房|master room"),
        (r"入住|搬入|mov(?:e|ing).?in|上旬|中旬|下旬", r"上旬|中旬|下旬|月底|月初|mid[- ]|early next month|late next month"),
        (r"卫|浴室|bathroom", r"[一二两三四五六七八九十0-9]+\s*(?:卫|浴室)|bathrooms?"),
        (
            r"猫|狗|犬|pet|cat|dog|husky|golden",
            r"大型犬|大狗|金毛|哈士奇|large.{0,12}(?:dog|breed)|husky|golden|[一二两三四五六七八九0-9]+只(?:小|大|大型|小型)?[猫狗犬]|(?:one|two|three|four|\d+)\s+(?:cats?|dogs?)",
        ),
        (r"书房|study", r"书房|study"),
        (r"噪音|吵|安静|noise|noisy|quiet", r"噪音|吵|安静|noise|noisy|quiet"),
        (r"抽烟|吸烟|smok", r"抽烟|吸烟|smok"),
        (r"夜班|白天.{0,6}睡|night shift|sleep", r"夜班|白天.{0,6}睡|night shift|sleep"),
        (
            r"预算|budget|上限.{0,8}[0-9]{3}|最多.{0,8}[0-9]{3}|ceiling|cap",
            r"预算.{0,35}[0-9]+\s*(?:到|至|[-–~])\s*[0-9]+|budget.{0,25}[0-9]+\s*[-–]\s*[0-9]+",
        ),
        (
            r"首选|偏好|prefer|备选",
            r"首选|偏好|prefer|备选|也(?:可以|可|接受|考虑)",
        ),
    ):
        for text in reversed((*users, message[:4000])):
            if not re.search(topic, text, re.IGNORECASE):
                continue
            if topic == r"首选|偏好|prefer|备选" and not re.search(
                r"或|也|\bor\b|also|alternativ", text, re.IGNORECASE
            ):
                break
            clauses = [
                c.strip()
                for c in requirement_clauses(text)
                if re.search(pattern, c, re.IGNORECASE)
                and not re.search(
                    r"不再要求|取消.{0,8}要求|no longer need", c, re.IGNORECASE
                )
            ]
            if not clauses and is_place_location_query(text):
                # Mentioning a school in a location question does not withdraw
                # an earlier request to live nearby. Search older owned intent.
                continue
            if clauses:
                details.extend(c[:240] for c in clauses[:2])
            break
    return ConsultationPacket(
        current_message=message[:4000],
        recent_user_messages=users,
        information_topics=tuple(topics),
        unprojected_details=tuple(dict.fromkeys(details))[:6],
    )
