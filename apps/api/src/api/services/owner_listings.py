"""Owner publication uses the shared normalizer within one caller-owned transaction."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.normalization import (
    FieldStatus,
    NormalizeListingRequest,
    OverallOutcome,
    normalize_fields,
)
from api.domain.owner_listing import (
    FINGERPRINT_VERSION,
    LEGACY_FINGERPRINT_VERSION,
    NEW_OWNER_FACT_FIELDS,
    FinalizeRequest,
    OwnerDraft,
    OwnerFieldIssue,
    OwnerIntakeError,
    OwnerListingDraft,
    OwnerPublishResult,
    content_digest,
)
from api.persistence.models import ListingSource, OwnerListingSubmission
from api.persistence.owner_listings import OwnerListingRepository
from api.services.normalization import (
    USER_PROVIDED_SOURCE_TYPES,
    normalize_single_listing,
)

FIELD_LABELS = {
    "address": "地址",
    "monthly_rent_sgd": "正数 SGD 月租",
    "rental_mode": "整租或合租模式",
    "max_occupants": "最多入住人数",
    "landlord_resident": "房东是否同住",
    "two_occupants_allowed": "是否接受两人入住",
    "two_occupant_rent_sgd": "两人入住月租",
    "utilities_included": "租金是否包含水电网",
    "cooking_allowed": "是否允许做饭",
    "private_bathroom": "是否独享浴室",
}

_OWNER_FACT_UNCERTAIN = re.compile(
    r"可能|也许|大概|大约|估计|应该|左右|上下|不确定|不清楚|待确认|待核实|"
    r"还没问|看情况|或者|还是|[?？]|\b(?:maybe|might|probably|unsure|not sure)\b",
    re.IGNORECASE,
)
_OWNER_FACT_CLAUSE = re.compile(r"[，,。；;!！\n]")
_OWNER_FACT_PATTERNS = {
    "landlord_resident": (
        re.compile(r"房东|屋主|\blandlord\b", re.IGNORECASE),
        re.compile(r"房东.{0,4}(?:不住|不同住|不在这住)|(?:没有|无)房东同住|屋主.{0,4}(?:不住|不同住)"),
        re.compile(r"房东.{0,4}(?:同住|一起住|住在|也住|住这里|住这)|有房东同住|屋主.{0,4}(?:同住|一起住|也住)"),
    ),
    "two_occupants_allowed": (
        re.compile(r"(?:两|2|双)人.{0,4}(?:住|入住|合住)|(?:住|入住|接受|允许|可|能).{0,4}(?:两|2|双)人"),
        re.compile(r"(?:不(?:接受|允许|能|可以|可)|禁止).{0,5}(?:两|2|双)人|(?:两|2|双)人.{0,4}(?:不能|不可以|不可|不允许)住"),
        re.compile(r"(?:可|可以|能|允许|接受).{0,5}(?:两|2|双)人(?:住|入住)?|(?:两|2|双)人.{0,4}(?:可|可以|能)住"),
    ),
    "utilities_included": (
        re.compile(r"水电网|水电和网络|\butilities\b", re.IGNORECASE),
        re.compile(r"(?:不包|不含|另算|自付).{0,4}(?:水电网|水电和网络)|(?:水电网|水电和网络).{0,4}(?:另算|自付|不包|不含)"),
        re.compile(r"(?:包|包含|包括|含).{0,4}(?:水电网|水电和网络)|(?:水电网|水电和网络).{0,4}(?:全包|包含|包括|已含)"),
    ),
    "cooking_allowed": (
        re.compile(r"做饭|煮饭|开火|烹饪"),
        re.compile(r"(?:不允许|不可以|不能|不可|禁止).{0,4}(?:做饭|煮饭|开火|烹饪)|(?:做饭|煮饭|开火|烹饪).{0,3}(?:不允许|不可以|不能)"),
        re.compile(r"(?:允许|可以|能|可).{0,4}(?:做饭|煮饭|开火|烹饪)"),
    ),
    "private_bathroom": (
        re.compile(r"独卫|独立卫生间|独享浴室|独立浴室|私人卫浴|共用卫生间|共用浴室"),
        re.compile(r"(?:没有|无|不是|非).{0,3}(?:独卫|独立卫生间|独享浴室|独立浴室)|共用(?:卫生间|浴室)"),
        re.compile(r"(?:有|带|配|是).{0,3}(?:独卫|独立卫生间|独享浴室|独立浴室)|(?:独卫|独立卫生间|独享浴室|独立浴室)(?:一间|可用)?$"),
    ),
}
_TWO_PERSON_RENT = re.compile(
    r"(?:两|2|双)人(?:入住|合住)?(?:的)?(?:月租|租金|价格|价)"
    r"\s*(?:是|为|每月)?\s*(?:SGD|S\$|\$)?\s*([0-9][0-9,]{2,6}(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
_MAX_OCCUPANTS = re.compile(
    r"(?:最多|最大|上限)(?:可|可以|能)?(?:住|入住|容纳)?\s*([1-9][0-9]?|[一二两三四五六七八九])\s*(?:人|位)"
    r"|(?:最大入住人数|最多入住人数)\s*(?:为|是)?\s*([1-9][0-9]?|[一二两三四五六七八九])",
)
_CHINESE_SMALL_COUNTS = dict(zip("一二两三四五六七八九", (1, 2, 2, 3, 4, 5, 6, 7, 8, 9)))


def reconcile_owner_chat_facts(
    proposed: dict[str, object] | None,
    user_messages: list[str],
    *,
    confirmed_draft: OwnerDraft | None = None,
) -> tuple[dict[str, object], tuple[str, ...]]:
    """Trust reviewed draft values, then apply the latest explicit owner correction."""
    listing = confirmed_draft.model_dump() if confirmed_draft else {}
    for field, value in (proposed or {}).items():
        if field not in (*NEW_OWNER_FACT_FIELDS, "max_occupants") and value is not None:
            listing[field] = value
    if confirmed_draft is None:
        # The untyped model proposal cannot establish provenance for these facts.
        listing.update({field: None for field in NEW_OWNER_FACT_FIELDS})
        listing["max_occupants"] = None
    observations: dict[str, bool | Decimal | None] = {}
    for message in user_messages[-1:] if confirmed_draft else user_messages:
        # The media notice is a synthetic chat turn, not an owner's assertion.
        if message.startswith("已上传") and "请结合这些媒体信息" in message:
            continue
        message = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", message)
        for clause in _OWNER_FACT_CLAUSE.split(message):
            clause = clause.strip()
            if not clause:
                continue
            uncertain = bool(_OWNER_FACT_UNCERTAIN.search(clause))
            capacity = _MAX_OCCUPANTS.findall(clause)
            if capacity:
                count_text = next((value for value in capacity[-1] if value), "")
                listing["max_occupants"] = (
                    None
                    if uncertain
                    else int(count_text)
                    if count_text.isdigit()
                    else _CHINESE_SMALL_COUNTS[count_text]
                )
            for field, (mention, negative, positive) in _OWNER_FACT_PATTERNS.items():
                if not mention.search(clause):
                    continue
                negative_found = bool(negative.search(clause))
                positive_found = bool(positive.search(clause))
                if (
                    field == "two_occupants_allowed"
                    and capacity
                    and not re.search(r"接受|允许|不(?:可|能|可以)", clause)
                ):
                    continue
                if not (negative_found or positive_found or uncertain):
                    continue
                observations[field] = None if uncertain else not negative_found
            if re.search(r"(?:两|2|双)人.{0,6}(?:月租|租金|价格|价)", clause):
                amounts = _TWO_PERSON_RENT.findall(clause)
                observations["two_occupant_rent_sgd"] = (
                    Decimal(amounts[0].replace(",", ""))
                    if not uncertain and len(amounts) == 1
                    else None
                )
    listing.update(observations)
    unconfirmed = tuple(
        field for field in NEW_OWNER_FACT_FIELDS if listing.get(field) is None
    )
    return listing, unconfirmed


def owner_media_policy_question(user_messages: list[str]) -> bool:
    if not user_messages:
        return False
    latest = user_messages[-1]
    return bool(
        re.search(r"图片|照片|示意图|媒体", latest)
        and re.search(r"发布|提交|要求|禁止", latest)
    )


def honest_owner_reply(
    reply: str, unconfirmed: tuple[str, ...], *, media_question: bool = False
) -> str:
    if media_question or re.search(r"图片|照片|示意图|媒体", reply) and re.search(
        r"真实.{0,5}照片|实景.{0,5}照片|不符合.{0,8}发布要求|"
        r"(?:不能|无法|不可).{0,8}发布|必须.{0,8}(?:上传|照片)",
        reply,
    ):
        return (
            "按当前页面规则，发布至少需要一张图片，视频可选。"
            "示意图不会仅因画面性质被系统拦截；请确保房源资料准确，"
            "其他必填项以页面校验结果为准。"
        )
    specific_terms = {
        "landlord_resident": r"(?:房东|屋主).{0,5}(?:住|同住)|(?:住|同住).{0,5}(?:房东|屋主)",
        "two_occupants_allowed": r"(?:两|2|双)人.{0,6}(?:住|入住|接受|允许)|(?:接受|允许|可住|可以住).{0,5}(?:两|2|双)人",
        "two_occupant_rent_sgd": r"两人月租|双人月租|两人价",
        "utilities_included": r"水电网|费用包含",
        "cooking_allowed": r"做饭|煮饭|开火",
        "private_bathroom": r"独卫|浴室|卫生间",
    }
    corrected = []
    for sentence in re.findall(r"[^。！？，,\n]+[。！？，,\n]?", reply):
        if re.search(r"图片|照片|示意图|媒体", sentence) and re.search(
            r"(?:不能|无法|不可|不符合|必须|需要).{0,18}(?:发布|上传)|"
            r"(?:发布|上传).{0,18}(?:不能|无法|不可|不符合|必须|需要)",
            sentence,
        ):
            corrected.append("上传能准确展示房源的照片有助于租客判断；是否可发布以页面校验为准。")
            continue
        claim = re.search(r"已确认|已经确认|都确认|全部确认|都记下|全部记录", sentence)
        blanket = re.search(r"居住条件|所有条件|全部条件|这些信息|这些条件", sentence)
        unsupported = any(
            re.search(specific_terms[field], sentence) for field in unconfirmed
        )
        question = re.search(r"[？?]|请问|是否|能否|吗[。！？，,\n]?$", sentence)
        corrected.append(
            "已记录表单中明确显示的条件；其余仍待核实。"
            if not question and (unsupported or claim and blanket)
            else sentence
        )
    return "".join(corrected)


def _legacy_request_hash(request: FinalizeRequest) -> str | None:
    payload = request.model_dump()
    listing = payload["listing"]
    if any(listing[field] is not None for field in (*NEW_OWNER_FACT_FIELDS, "max_occupants")):
        return None
    for field in (*NEW_OWNER_FACT_FIELDS, "max_occupants"):
        listing.pop(field)
    return content_digest(
        {"version": LEGACY_FINGERPRINT_VERSION, "request": payload}
    )


def _legacy_content_fingerprint(normalized, draft, media_hashes) -> str | None:
    if any(
        normalized.fields[field].status != FieldStatus.MISSING
        for field in NEW_OWNER_FACT_FIELDS
    ):
        return None
    return content_digest(
        {
            "version": LEGACY_FINGERPRINT_VERSION,
            "fields": {
                name: field.value
                for name, field in normalized.fields.items()
                if name not in NEW_OWNER_FACT_FIELDS
            },
            "rental_mode": draft.rental_mode,
            "lease_term": draft.lease_term,
            "media_hashes": media_hashes,
        }
    )


def assess_owner_draft(
    value: dict | None,
) -> tuple[OwnerDraft | None, tuple[OwnerFieldIssue, ...]]:
    """Model readiness never authorizes persistence; validate its actual proposal."""
    try:
        draft = OwnerDraft.model_validate(value or {})
    except ValidationError as exc:
        return None, _validation_issues(exc)
    try:
        complete = OwnerListingDraft.model_validate(draft.model_dump())
    except ValidationError as exc:
        return draft, _validation_issues(exc)
    return complete, ()


def _validation_issues(error: ValidationError) -> tuple[OwnerFieldIssue, ...]:
    return tuple(
        OwnerFieldIssue(
            field=str(item["loc"][0]) if item["loc"] else "listing",
            code="OWNER_INTAKE.INVALID_FIELD",
            message=f"请补充或更正{FIELD_LABELS.get(str(item['loc'][0]), str(item['loc'][0]))}。"
            if item["loc"]
            else "请更正房源信息。",
        )
        for item in error.errors(include_input=False, include_context=False)
    )


def publish_owner_listing(
    session: Session, *, owner: str, request: FinalizeRequest, source_id: str
) -> OwnerPublishResult:
    repository = OwnerListingRepository(session)
    request_hash = content_digest({"version": FINGERPRINT_VERSION, "request": request})
    repository.lock("owner-operation", owner, str(request.upload_session_id))
    receipt = repository.receipt(owner, request.upload_session_id)
    if receipt is not None:
        accepted_hash = (
            _legacy_request_hash(request)
            if receipt.fingerprint_version == LEGACY_FINGERPRINT_VERSION
            else request_hash
        )
        if receipt.request_hash != accepted_hash:
            raise OwnerIntakeError("OWNER_INTAKE.IDEMPOTENCY_CONFLICT", 409)
        return OwnerPublishResult.model_validate(receipt.response_payload).model_copy(
            update={"replayed": True}
        )

    try:
        configured_source_id = UUID(source_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise OwnerIntakeError("INTAKE.SOURCE_NOT_CONFIGURED", 503) from exc
    source = session.get(ListingSource, configured_source_id)
    if source is None or source.source_type not in USER_PROVIDED_SOURCE_TYPES:
        raise OwnerIntakeError("INTAKE.SOURCE_NOT_CONFIGURED", 503)

    draft = request.listing
    raw_fields = draft.raw_fields()
    normalized = normalize_fields(raw_fields, approved_source_contract=False)
    issues = tuple(
        OwnerFieldIssue(
            field=name,
            code=field.issue_code or "OWNER_INTAKE.INVALID_FIELD",
            message="请更正此字段。",
        )
        for name, field in normalized.fields.items()
        if field.status in {FieldStatus.INVALID, FieldStatus.AMBIGUOUS}
    )
    if issues:
        raise OwnerIntakeError("OWNER_INTAKE.INVALID_FIELDS", 422, issues)

    assets = repository.media(owner, request.upload_session_id, request.media_ids)
    if len(assets) != len(request.media_ids) or any(
        asset.listing_id is not None for asset in assets
    ):
        raise OwnerIntakeError("OWNER_INTAKE.MEDIA_INVALID", 422)
    if not any(asset.media_type == "image" for asset in assets):
        raise OwnerIntakeError("MEDIA.IMAGE_REQUIRED", 422)
    media_hashes = sorted({asset.sha256 for asset in assets})
    fingerprint = content_digest(
        {
            "version": FINGERPRINT_VERSION,
            "fields": {name: field.value for name, field in normalized.fields.items()},
            "rental_mode": draft.rental_mode,
            "lease_term": draft.lease_term,
            "media_hashes": media_hashes,
        }
    )
    repository.lock("owner-content", owner, str(source.id), fingerprint)
    duplicate = repository.duplicate(owner, source.id, fingerprint)
    if duplicate is None:
        legacy_fingerprint = _legacy_content_fingerprint(
            normalized, draft, media_hashes
        )
        if legacy_fingerprint is not None:
            duplicate = session.scalar(
                select(OwnerListingSubmission).where(
                    OwnerListingSubmission.owner_user_id == owner,
                    OwnerListingSubmission.source_id == source.id,
                    OwnerListingSubmission.fingerprint_version
                    == LEGACY_FINGERPRINT_VERSION,
                    OwnerListingSubmission.content_fingerprint == legacy_fingerprint,
                    OwnerListingSubmission.outcome == "created",
                )
            )
    submission_id = uuid4()
    if duplicate:
        listing = repository.listing(duplicate.listing_id)
        if listing is None:
            raise OwnerIntakeError("OWNER_INTAKE.RESULT_UNAVAILABLE", 409)
        observation_id = duplicate.observation_id
        outcome = "duplicate"
        media_count = repository.media_count(listing.id)
    else:
        now = datetime.now(UTC)
        result = normalize_single_listing(
            session,
            NormalizeListingRequest(
                source_id=source.id,
                source_provenance="user_provided",
                external_listing_id=f"owner-{submission_id}",
                observed_at=now,
                fields=raw_fields,
            ),
            evidence={"status": "active", "lease_term": draft.lease_term},
        )
        if (
            result.outcome != OverallOutcome.RECORDED
            or result.identity.listing_id is None
            or result.observation_id is None
        ):
            raise OwnerIntakeError("OWNER_INTAKE.NORMALIZATION_REJECTED", 422)
        listing = repository.listing(result.identity.listing_id)
        if listing is None:
            raise OwnerIntakeError("OWNER_INTAKE.RESULT_UNAVAILABLE", 409)
        listing.listing_type = "room" if draft.rental_mode == "shared" else "whole_unit"
        listing.listed_at = now
        listing.publication_status = "published"
        listing.published_by = owner
        listing.published_at = now
        repository.attach(listing.id, assets, request.media_ids)
        observation_id = result.observation_id
        outcome = "created"
        media_count = len(assets)

    response = OwnerPublishResult(
        listing_id=listing.id,
        submission_id=submission_id,
        media_count=media_count,
        status=listing.status,
        publication_status=listing.publication_status,
        outcome=outcome,
    )
    repository.record(
        OwnerListingSubmission(
            id=submission_id,
            owner_user_id=owner,
            upload_session_id=request.upload_session_id,
            source_id=source.id,
            request_hash=request_hash,
            fingerprint_version=FINGERPRINT_VERSION,
            content_fingerprint=fingerprint,
            outcome=outcome,
            listing_id=listing.id,
            observation_id=observation_id,
            response_payload=response.model_dump(mode="json"),
        )
    )
    return response
