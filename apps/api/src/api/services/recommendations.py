from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.domain.preferences import PreferenceField, PreferenceState
from api.domain.recommendations import (
    RecommendationBinding,
    RecommendationCandidate,
    RecommendationExperience,
    RecommendationQuestion,
    RecommendationStatus,
    RelaxationProposal,
)
from api.domain.screening import CriterionType, DecisionStatus
from api.domain.search import (
    SEARCH_SCORE_VERSION,
    ListingSearchRequest,
    ListingSearchResult,
)
from api.domain.selection_advice import selection_advice
from api.persistence.models import (
    CommuteRouteCache,
    RentalRecommendationSnapshot,
    UserTask,
)
from api.services.media import restore_recommendation_media
from api.services.rental_preferences import (
    RentalPreferenceNotFoundError,
    RentalPreferenceRevisionConflictError,
)


def should_search(state: PreferenceState) -> bool:
    """A single validated preference is enough to start progressive discovery."""
    return bool(state.values)


class RecommendationService:
    def __init__(self, session: Session):
        self.session = session

    def build_and_store(
        self,
        *,
        user_id: str,
        task_id: UUID,
        workflow_run_id: UUID,
        state: PreferenceState,
        search_request: ListingSearchRequest,
        search_result: ListingSearchResult,
        advisor=None,
        route_context=None,
    ) -> RecommendationExperience:
        task = self.session.scalar(
            select(UserTask).where(UserTask.id == task_id, UserTask.user_id == user_id).with_for_update()
        )
        if task is None:
            raise RentalPreferenceNotFoundError

        feedback = state.consultation.listing_feedback
        current_feedback = PreferenceState.model_validate(getattr(task, "preference_state", None) or {}).consultation.listing_feedback
        if current_feedback.revision != feedback.revision:
            raise RentalPreferenceRevisionConflictError
        if advisor is not None and task.preference_revision != state.revision:
            raise RentalPreferenceRevisionConflictError

        generated_at = datetime.now(UTC)
        snapshot_id = uuid4()
        selected = (
            list(search_result.listings[:5])
            if advisor is None
            else [
                r
                for r in search_result.listings
                if str(r.listing_id) in advisor.candidate_ids
            ]
        )
        selected = [r for r in selected if r.listing_id not in feedback.rejected_listing_ids]
        alternatives = ()
        preview = ()
        routes = (
            self._routes(
                user_id=user_id,
                task_id=task_id,
                revision=state.revision,
                context=route_context,
            )
            if route_context
            else {}
        )
        candidates = tuple(
            self._candidate(
                item, routes.get(item.listing_id), route_validated=bool(route_context)
            )
            for item in selected
        )
        confirmed = tuple(
            item for item in candidates if item.category == "confirmed_match"
        )
        needs_confirmation = tuple(
            item for item in candidates if item.category == "needs_confirmation"
        )

        if advisor is not None:
            alternatives = (
                tuple(c for c in candidates if c.listing.advisor_group == "alternative")
                if advisor.action != "preview"
                else ()
            )
            preview = candidates if advisor.action == "preview" else ()
            confirmed = (
                tuple(c for c in candidates if c.listing.advisor_group == "primary")
                if advisor.action == "recommend"
                else ()
            )
            needs_confirmation = (
                tuple(c for c in candidates if c.listing.advisor_group == "pending")
                if advisor.action not in {"preview", "ask", "confirm", "advise"}
                else ()
            )

        if search_result.location_resolution.status == "ambiguous":
            status = RecommendationStatus.AMBIGUOUS
        elif candidates:
            status = RecommendationStatus.RESULTS
        else:
            status = RecommendationStatus.NO_RESULTS

        catalog_revision = (
            search_result.projection.catalog_revision
            if search_result.projection
            else "unavailable"
        )
        from api.domain.advisor_ranking import RANKING_VERSION, SCORE_VERSION

        score_version = (
            (selected[0].score_version if selected else SCORE_VERSION)
            if advisor is not None
            else (selected[0].score_version if selected else SEARCH_SCORE_VERSION)
        )
        binding = RecommendationBinding(
            feedback_revision=feedback.revision,
            snapshot_id=snapshot_id,
            task_id=task_id,
            workflow_run_id=workflow_run_id,
            preference_revision=state.revision,
            catalog_revision=catalog_revision,
            rule_set_version=search_result.rule_set_version,
            score_version=score_version,
            observation_ids=tuple(item.observation_id for item in selected),
            generated_at=generated_at,
            ranking_policy_version=RANKING_VERSION if advisor is not None else None,
            owner_scope=user_id if advisor is not None else None,
            listing_fact_revisions={
                str(item.listing_id): str(item.observation_id) for item in selected
            },
            route_context_id=UUID(route_context["batch_id"]) if route_context else None,
            route_policy_version="advisor-route-v1" if route_context else None,
            origin_geo_revisions={
                str(listing_id): str(route.origin_geo_fact_id)
                for listing_id, route in routes.items()
            },
            route_evidence_revisions={
                str(listing_id): str(route.id) for listing_id, route in routes.items()
            },
            expires_at=min(
                [
                    generated_at + timedelta(minutes=30),
                    *(route.expires_at for route in routes.values()),
                ]
            )
            if advisor is not None
            else None,
        )
        disclosures = (
            self._disclosures(search_result, candidates) if advisor is None else ()
        )
        relaxations = (
            self._relaxations(state, search_result)
            if not candidates and advisor is None
            else ()
        )
        next_question = (
            self._next_question(state, selected)
            if advisor is None
            else (
                RecommendationQuestion(
                    field=advisor.questions[0].field.value,
                    question=advisor.questions[0].question,
                    reason=advisor.questions[0].reason,
                    affected_candidate_count=advisor.affected_candidate_count,
                )
                if advisor.questions
                else None
            )
        )
        summary = self._summary(
            status=status,
            confirmed_count=len(confirmed),
            needs_count=len(needs_confirmation),
            disclosures=disclosures,
            relaxations=relaxations,
            question=next_question,
        )
        if advisor is not None:
            summary = advisor.summary
        recommendation_result = search_result.model_copy(
            update={
                "listings": tuple(selected),
                "next_cursor": None,
                **(
                    {
                        "total": len(selected),
                        "eligible_total": sum(
                            r.eligibility.value == "eligible" for r in selected
                        ),
                        "needs_confirmation_total": sum(
                            r.eligibility.value == "needs_confirmation"
                            for r in selected
                        ),
                    }
                    if advisor is not None
                    else {}
                ),
            }
        )
        advice_pool = search_result.model_copy(update={
            "listings": tuple(r for r in search_result.listings
                              if r.listing_id not in feedback.rejected_listing_ids),
        })
        advice = (
            selection_advice(action=advisor.action, result=advice_pool,
                             displayed_ids={r.listing_id for r in selected})
            if advisor is not None else None
        )
        experience = RecommendationExperience(
            selection_advice=advice,
            status=status,
            binding=binding,
            search_result=recommendation_result,
            confirmed_matches=confirmed,
            needs_confirmation=needs_confirmation,
            high_impact_disclosures=disclosures,
            relaxation_proposals=relaxations,
            next_question=next_question,
            summary_text=summary,
            advisor=advisor,
            alternatives=alternatives,
            preview=preview,
        )
        if advisor is not None and search_result.projection is not None:
            from api.services.search import _projection_metadata

            if _projection_metadata(self.session).catalog_revision != catalog_revision:
                raise RentalPreferenceRevisionConflictError

        self.session.add(
            RentalRecommendationSnapshot(
                id=snapshot_id,
                task_id=task_id,
                workflow_run_id=workflow_run_id,
                preference_revision=state.revision,
                status=status.value,
                catalog_revision=catalog_revision,
                rule_set_version=search_result.rule_set_version,
                score_version=score_version,
                request_payload=search_request.model_dump(mode="json"),
                response_payload=experience.json_payload(),
            )
        )
        self.session.flush()
        return experience

    def current(self, *, user_id: str, task_id: UUID) -> RecommendationExperience:
        task = self.session.scalar(
            select(UserTask).where(UserTask.id == task_id, UserTask.user_id == user_id)
        )
        if task is None:
            raise RentalPreferenceNotFoundError
        feedback_revision = PreferenceState.model_validate(getattr(task, "preference_state", None) or {}).consultation.listing_feedback.revision
        row = self.session.scalar(
            select(RentalRecommendationSnapshot)
            .where(
                RentalRecommendationSnapshot.task_id == task_id,
                func.coalesce(RentalRecommendationSnapshot.response_payload["binding"]["feedback_revision"].astext, "0") == str(feedback_revision),
                RentalRecommendationSnapshot.preference_revision
                == task.preference_revision,
            )
            .order_by(RentalRecommendationSnapshot.created_at.desc())
            .limit(1)
        )
        if row is None:
            raise RentalPreferenceNotFoundError
        experience = RecommendationExperience.model_validate(
            restore_recommendation_media(self.session, row.response_payload)
        )
        from api.services.search import _projection_metadata

        catalog_current = _projection_metadata(self.session).catalog_revision == experience.binding.catalog_revision
        experience = experience.model_copy(update={"binding": experience.binding.model_copy(update={"context_current": catalog_current})})
        if experience.binding.route_context_id:
            from api.persistence.models import AdvisorRouteBatch
            from api.services.advisor_routes import AdvisorRouteService

            batch = self.session.get(
                AdvisorRouteBatch, experience.binding.route_context_id
            )
            current = bool(
                batch
                and batch.status == "completed"
                and AdvisorRouteService(self.session).fence(batch)
            )
            experience = experience.model_copy(
                update={
                    "binding": experience.binding.model_copy(
                        update={"context_current": current and catalog_current}
                    )
                }
            )
        return experience

    def _routes(
        self, *, user_id: str, task_id: UUID, revision: int, context=None
    ) -> dict[UUID, CommuteRouteCache]:
        if not context:
            return {}
        now = datetime.now(UTC)
        from api.persistence.models import AdvisorRouteBatch
        from api.services.advisor_routes import AdvisorRouteService

        batch = self.session.get(AdvisorRouteBatch, UUID(context["batch_id"]))
        if (
            batch is None
            or batch.user_id != user_id
            or batch.task_id != task_id
            or not AdvisorRouteService(self.session).fence(batch)
        ):
            return {}
        rows = self.session.scalars(
            select(CommuteRouteCache).where(
                CommuteRouteCache.id.in_(
                    [UUID(value) for value in context["cache_ids"]]
                ),
                CommuteRouteCache.user_id == user_id,
                CommuteRouteCache.task_id == task_id,
                CommuteRouteCache.preference_revision == revision,
                CommuteRouteCache.status.in_(("available", "unavailable")),
                CommuteRouteCache.stale.is_(False),
                CommuteRouteCache.expires_at > now,
            )
        ).all()
        return {item.listing_id: item for item in rows}

    @staticmethod
    def _candidate(
        listing, route: CommuteRouteCache | None, *, route_validated=False
    ) -> RecommendationCandidate:
        if not route_validated:
            route = None
        misses = []
        unknowns = list(listing.missing_fields)
        for decision in listing.screening.decisions:
            if decision.status == DecisionStatus.SOFT_MISS:
                misses.append(decision.explanation)
            elif decision.status in {
                DecisionStatus.UNKNOWN,
                DecisionStatus.UNSUPPORTED,
            }:
                unknowns.append(decision.explanation)
        satisfied = tuple(reason.explanation for reason in listing.match_reasons)
        if listing.advisor_evidence is not None:
            names = {
                "monthly_rent_sgd": "月租预算",
                "bedrooms": "卧室数",
                "max_occupants": "入住人数",
                "furnished_status": "家具",
                "availability_date": "入住日期",
                "property_type": "房型",
                "lease.term": "租期",
                "rental.privacy": "房间隐私",
                "commute.max_minutes": "通勤",
                "transit.mrt": "地铁距离",
                "price_period": "月租计价",
                "landlord_resident": "屋主同住条件",
                "private_bathroom": "独立卫生间",
                "cooking_allowed": "做饭政策",
                "utilities_included": "包含水电网",
                "two_occupants_allowed": "双人入住政策",
                "two_occupant_rent_sgd": "双人总月租",
                "policy.pets": "宠物要求",
                "policy.cooking": "做饭要求",
                "policy.visitors": "访客要求",
                "amenities": "居住设施",
            }
            satisfied = tuple(
                dict.fromkeys(
                    names.get(d.evidence.field, "已核实条件") + "符合要求"
                    for d in listing.screening.decisions
                    if d.status.value in {"HARD_PASS", "SOFT_MATCH"}
                )
            )
            if listing.monthly_rent_sgd is not None:
                satisfied = (f"月租 S${listing.monthly_rent_sgd:g}",) + satisfied
            if any(
                r.code in {"LOCATION_MATCHED", "SOFT_LOCATION_MATCHED"}
                for r in listing.match_reasons
            ):
                satisfied += ("地址符合目标区域；不代表已验证实际通勤。",)
            misses = [
                names.get(d.evidence.field, "居住偏好") + "与偏好有差异"
                for d in listing.screening.decisions
                if d.status.value == "SOFT_MISS"
            ]
            if any(r.code == "SOFT_LOCATION_MISSED" for r in listing.match_reasons):
                misses.append("地址不在优先区域内，作为区域备选。")
            for d in listing.screening.decisions:
                if (
                    d.type == "maximum_monthly_rent_sgd"
                    and d.status.value == "SOFT_MISS"
                    and listing.monthly_rent_sgd is not None
                ):
                    misses.append(
                        f"比预算参考高 S${listing.monthly_rent_sgd - Decimal(str(d.target)):g}，尚未调整你的预算。"
                    )
            unknowns = list(
                dict.fromkeys(
                    names.get(d.evidence.field, "必要居住条件") + "尚无可验证依据"
                    for d in listing.screening.decisions
                    if d.status.value in {"UNKNOWN", "UNSUPPORTED"}
                )
            )
            if not listing.advisor_evaluation:
                unknowns.append("下一步可打开来源核对可租状态及以上待核实信息。")
        verification = "打开来源核对当前可租状态。"
        if (
            listing.advisor_evaluation is not None
            and listing.advisor_evidence is not None
        ):
            from api.domain.advisor_ranking import WEIGHTS
            from api.domain.candidate_evaluation import FIELD_MAP

            missing = sorted(
                (
                    c
                    for c in listing.advisor_evaluation.criteria
                    if c.result == "unknown"
                ),
                key=lambda c: (
                    c.severity != "hard",
                    -WEIGHTS[c.importance.value],
                    c.criterion.value,
                ),
            )
            if missing:
                criterion = missing[0].criterion
                verification = (
                    "请先核实："
                    + names.get(
                        FIELD_MAP.get(criterion, criterion.value), "关键居住条件"
                    )
                    + "；现有资料尚无可验证依据。"
                )
        if listing.ranking_components:
            satisfied += (
                (
                    "已按你明确表达的价格优先，对同组已核实月租作比较。"
                    if listing.ranking_components[0].weight == 3
                    else "已按你表达的价格偏好及当前重要度，比较同组已核实月租。"
                ),
            )
        if route is not None and route.status == "available":
            walking = (
                f"步行{route.walking_seconds / 60:.1f}分钟"
                if route.walking_seconds is not None
                else "步行时间未提供"
            )
            transfers = (
                f"换乘{route.transfers}次"
                if route.transfers is not None
                else "换乘数未提供"
            )
            satisfied += (
                f"{route.travel_at.astimezone(ZoneInfo(route.timezone)).isoformat()} 出发 · {'公共交通' if route.mode == 'transit' else '步行'} · {route.total_seconds / 60:.1f}分钟；{walking}，{transfers}。",
            )
        return RecommendationCandidate(
            listing=listing,
            category=(
                "confirmed_match"
                if listing.eligibility.value == "eligible"
                else "needs_confirmation"
            ),
            satisfied=satisfied,
            tradeoffs=tuple(dict.fromkeys(misses)),
            unknowns=tuple(dict.fromkeys(unknowns)),
            route_evidence_id=route.id if route else None,
            route_queried_at=route.queried_at if route else None,
            why_suitable=(
                "已核实条件符合，没有已知硬条件冲突。"
                if listing.advisor_group == "primary"
                else "没有已知硬条件冲突，但存在明确偏好取舍。"
                if listing.advisor_group == "alternative"
                else "仅供初步核对，关键证据仍待确认。"
            )
            if listing.advisor_evaluation
            else None,
            next_verification=verification if listing.advisor_evaluation else None,
        )

    @staticmethod
    def _disclosures(search_result, candidates) -> tuple[str, ...]:
        items: list[str] = []
        if any(
            item.status == "ambiguous"
            for item in search_result.soft_location_resolutions
        ):
            items.append(
                "地点软偏好仍有歧义，未据此排除房源或认定地点匹配，请明确期望区域。"
            )
        if search_result.location_resolution.status == "ambiguous":
            items.append(
                search_result.location_resolution.explanation
                or "地点仍有歧义，未把区域中心当作房源位置。"
            )
        if any(item.category == "needs_confirmation" for item in candidates):
            items.append("“待确认”房源缺少部分硬条件证据，不代表已经满足这些条件。")
        if candidates and not any(item.route_evidence_id for item in candidates):
            items.append("当前候选尚无有效路线证据，通勤时间没有被视为已验证条件。")
        if search_result.unavailable_dimensions:
            items.append(
                "当前库存无法验证："
                + "、".join(search_result.unavailable_dimensions)
                + "。"
            )
        if 0 < len(candidates) < 3:
            items.append(
                f"当前快照只有 {len(candidates)} 个可展示候选，未补造到 3 个。"
            )
        return tuple(items)

    @staticmethod
    def _next_question(
        state: PreferenceState, listings
    ) -> RecommendationQuestion | None:
        if state.pending_clarifications:
            item = state.pending_clarifications[0]
            return RecommendationQuestion(
                field=item.field.value,
                question=f"请确认一下「{item.field.value}」：{item.reason}",
                reason="该字段存在歧义，确认后会重新生成候选快照。",
                affected_candidate_count=len(listings),
            )
        existing = {item.field for item in state.values}
        dimensions = [
            (
                PreferenceField.BUDGET_MAX_MONTHLY_SGD,
                "monthly_rent_sgd",
                "你的最高月租预算是多少？",
            ),
            (PreferenceField.BEDROOMS_MINIMUM, "bedrooms", "至少需要几间卧室？"),
            (
                PreferenceField.PROPERTY_TYPE,
                "property_type",
                "你偏好 HDB、公寓还是不限房型？",
            ),
            (PreferenceField.FURNISHING, "furnished_status", "你对家具配置有要求吗？"),
        ]
        ranked: list[tuple[int, PreferenceField, str]] = []
        for field, attribute, question in dimensions:
            if field in existing:
                continue
            values = {
                getattr(item, attribute)
                for item in listings
                if getattr(item, attribute) is not None
            }
            affected = len(listings) if len(values) > 1 else 0
            if affected:
                ranked.append((affected, field, question))
        if not ranked:
            return None
        affected, field, question = max(
            ranked, key=lambda item: (item[0], item[1].value)
        )
        return RecommendationQuestion(
            field=field.value,
            question=question,
            reason=f"当前 {affected} 个候选在这一条件上有差异，回答后最能改变排序或资格。",
            affected_candidate_count=affected,
        )

    @staticmethod
    def _relaxations(
        state: PreferenceState, result: ListingSearchResult
    ) -> tuple[RelaxationProposal, ...]:
        values = {item.field: item for item in state.values}
        proposals: list[RelaxationProposal] = []
        for failure in sorted(
            result.hard_failure_summary, key=lambda item: item.count, reverse=True
        ):
            if failure.criterion_type == CriterionType.MAX_MONTHLY_RENT_SGD:
                current = values.get(PreferenceField.BUDGET_MAX_MONTHLY_SGD)
                if current:
                    proposed = (
                        int(
                            (
                                Decimal(str(current.value)) * Decimal("1.10") / 50
                            ).to_integral_value(rounding=ROUND_CEILING)
                        )
                        * 50
                    )
                    proposals.append(
                        RelaxationProposal(
                            proposal_id="raise-budget-10pct",
                            field=PreferenceField.BUDGET_MAX_MONTHLY_SGD.value,
                            label=f"把预算提高到 S${proposed}",
                            current_value=str(current.value),
                            proposed_value=str(proposed),
                            explanation=f"这项硬条件排除了 {failure.count} 条库存记录。",
                            acceptance_message=f"我接受把最高月租调整为 S${proposed}",
                        )
                    )
            elif failure.criterion_type == CriterionType.MIN_BEDROOMS:
                current = values.get(PreferenceField.BEDROOMS_MINIMUM)
                if current and int(current.value) > 1:
                    proposed = int(current.value) - 1
                    proposals.append(
                        RelaxationProposal(
                            proposal_id="lower-bedroom-minimum",
                            field=PreferenceField.BEDROOMS_MINIMUM.value,
                            label=f"把最少卧室改为 {proposed}",
                            current_value=str(current.value),
                            proposed_value=str(proposed),
                            explanation=f"这项硬条件排除了 {failure.count} 条库存记录。",
                            acceptance_message=f"我接受把最少卧室调整为 {proposed} 间",
                        )
                    )
            if len(proposals) >= 3:
                break
        return tuple(proposals)

    @staticmethod
    def _summary(
        *, status, confirmed_count, needs_count, disclosures, relaxations, question
    ) -> str:
        if status == RecommendationStatus.AMBIGUOUS:
            text = "地点仍有歧义，我没有把任何房源宣称为地点匹配。"
        elif status == RecommendationStatus.NO_RESULTS:
            text = "当前库存没有满足已确认硬条件的房源；我没有自动放宽任何条件。"
            if relaxations:
                text += " 你可以明确接受下方某个放宽建议后重新匹配。"
        else:
            text = f"当前权威快照包含 {confirmed_count} 个确认匹配、{needs_count} 个待确认候选。"
        if disclosures:
            text += " 重要说明：" + disclosures[0]
        if question:
            text += " " + question.question
        return text
