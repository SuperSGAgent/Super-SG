from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.domain.listing_claims import FIELD_LABELS, assess_listing_claims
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


class CandidateAssessmentConflictError(RentalPreferenceRevisionConflictError, ValueError):
    """Owned context changed: existing HTTP409 boundary, never an internal500.

    ValueError remains for legacy pure callers; the HTTP layer catches the
    existing typed revision conflict before the generic internal-error handler.
    """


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
        observed_route_ids=None,
        decision_by_listing_id: Mapping | None = None,
        source_inspection_ids=(),
        allow_source_pending: bool = False,
        route_work=None,
        source_verification=None,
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
        from api.domain.rental_route_work import RouteWorkPolicy
        route_deferred = isinstance(route_work, RouteWorkPolicy) and route_work.deferred
        if route_deferred and advisor is not None:
            advisor = advisor.model_copy(update={'action': 'preview'})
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
        # Final projection applies the domain contract independently of model
        # action labels. Only the caller's actual source-inspection consent can
        # authorize raw examples; preview/ask are not such consent. The separate
        # source-verification readview below permits only qualified pending offer
        # facts, never raw-source consent or a personal-fit upgrade.
        inspection_ids = {str(value) for value in source_inspection_ids}
        decisions = self._decisions(search_result.listings, state, decision_by_listing_id,
            owner_id=user_id, task_id=task_id,
            catalog_revision=search_result.projection.catalog_revision if search_result.projection else None)
        from api.domain.preference_identity import state_identity
        from api.services.rental_progressive_gate import personal_publication_allowed
        from api.services.rental_source_verification import (
            SourceVerificationProjection,
            pending_comparable,
        )
        pending_ids = set()
        if source_verification is not None:
            if (not isinstance(source_verification, SourceVerificationProjection)
                    or source_verification.owner_id != str(user_id)
                    or source_verification.task_id != str(task_id)
                    or source_verification.run_id != str(workflow_run_id)
                    or source_verification.preference_identity != state_identity(state)
                    or source_verification.catalog_revision != getattr(search_result.projection, 'catalog_revision', None)):
                raise CandidateAssessmentConflictError('SOURCE_VERIFICATION_PREVIEW_STALE')
            pending_ids = {str(key) for key in source_verification.answer.listing_ids}
            if not pending_ids or not pending_ids <= {str(row.listing_id) for row in search_result.listings
                    if personal_publication_allowed(row, state)
                    and pending_comparable(row, decisions[str(row.listing_id)], mode=source_verification.mode)}:
                raise CandidateAssessmentConflictError('SOURCE_VERIFICATION_PREVIEW_NOT_PROVEN')
            if advisor is not None:
                advisor = advisor.model_copy(update={'action': 'preview'})
        allowed = {
            str(row.listing_id): self._project_listing(
                row, decisions[str(row.listing_id)],
                source_only=str(row.listing_id) in inspection_ids,
                allow_source_pending=allow_source_pending or str(row.listing_id) in pending_ids,
                allow_user_pending=str(row.listing_id) in pending_ids,
            )
            for row in search_result.listings
            if row.listing_id not in feedback.rejected_listing_ids
        }
        allowed = {key: row for key, row in allowed.items() if row is not None}
        if route_deferred or pending_ids:
            allowed = {key: self._route_deferred_preview_listing(row)
                       if route_deferred or key in pending_ids else row
                       for key, row in allowed.items()}
        selected = [allowed[str(row.listing_id)] for row in selected
                    if str(row.listing_id) in allowed]
        selected_ids = {str(row.listing_id) for row in selected}
        if advisor is not None:
            original_ids = set(advisor.candidate_ids)
            advisor = advisor.model_copy(update={
                "candidate_ids": tuple(value for value in advisor.candidate_ids
                                       if value in selected_ids),
                **({"summary": "尚需确认关键入住条件，暂不把这些广告作为适合你的推荐。"}
                   if original_ids - selected_ids else {}),
            })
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
        routes = {key: value for key, value in routes.items()
                  if str(key) in selected_ids}
        observed_routes = {}
        if observed_route_ids:
            from api.services.conversation_route_evidence import bound_route_records
            observed_routes = bound_route_records(self.session,user_id=user_id,
                task_id=task_id,state=state,refs=observed_route_ids)
            selected_ids = {item.listing_id for item in selected}
            observed_routes = {key:row for key,row in observed_routes.items() if key in selected_ids}
            routes.update(observed_routes)
        candidates = tuple(
            self._candidate(
                item, routes.get(item.listing_id), route_validated=bool(route_context) or item.listing_id in observed_routes,
                source_only=str(item.listing_id) in inspection_ids,
                decision=decisions[str(item.listing_id)],
                route_deferred=route_deferred,
                source_pending_preview=str(item.listing_id) in pending_ids,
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
            personal_candidates = tuple(c for c in candidates if str(c.listing.listing_id) not in inspection_ids)
            source_candidates = tuple(c for c in candidates if str(c.listing.listing_id) in inspection_ids)
            alternatives = (
                tuple(c for c in personal_candidates if c.listing.advisor_group == "alternative")
                if advisor.action != "preview"
                else ()
            )
            preview = (*personal_candidates, *source_candidates) if advisor.action == "preview" else source_candidates
            confirmed = (
                tuple(c for c in personal_candidates if c.listing.advisor_group == "primary" and c.category == "confirmed_match")
                if advisor.action == "recommend"
                else ()
            )
            needs_confirmation = (
                tuple(c for c in personal_candidates if c.listing.advisor_group == "pending")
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

        # Owned source cards use the advisor's presentation order, not the
        # unranked retrieval row's legacy search score version. Keep the same
        # current binding contract as other advisor previews after cold reload.
        score_version = (
            (SCORE_VERSION if inspection_ids else selected[0].score_version if selected else SCORE_VERSION)
            if advisor is not None
            else (selected[0].score_version if selected else SEARCH_SCORE_VERSION)
        )
        from api.domain.rental_decision import (
            ASSESSMENT_POLICY_VERSION,
            snapshot_context_identity,
        )
        binding = RecommendationBinding(
            assessment_policy_version=ASSESSMENT_POLICY_VERSION,
            assessment_context_identity=snapshot_context_identity(state, user_id, task_id, catalog_revision),
            candidate_assessment_revisions={str(row.listing_id): decisions[str(row.listing_id)].assessment_identity for row in selected},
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
            context_current=True if observed_routes else None,
            route_policy_version=("advisor-route-v1" if route_context else
                "conversation-route-observation-v1" if observed_routes else None),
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
            "listings": tuple(row for key, row in allowed.items()
                              if key not in inspection_ids),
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

    @staticmethod
    def _decisions(rows, state, supplied, *, owner_id=None, task_id=None, catalog_revision=None):
        from api.domain.rental_decision import (
            assess_candidate,
            assessment_input,
            assessment_is_current,
            decision_evidence,
        )

        supplied = {str(key): value for key, value in (supplied or {}).items()}
        decisions = {}
        for row in rows:
            decision = supplied.get(str(row.listing_id)) or getattr(row, "candidate_assessment", None)
            if assessment_is_current(decision, row, state):
                context = decision.assessment_context
                if ((context.owner_id is not None and context.owner_id != str(owner_id))
                        or (context.task_id is not None and context.task_id != str(task_id))
                        or (context.catalog_revision is not None and context.catalog_revision != catalog_revision)):
                    raise CandidateAssessmentConflictError("CANDIDATE_ASSESSMENT_CONTEXT_MISMATCH")
                unexplained_pending = (str(row.listing_id) in supplied
                    and decision.eligibility == "needs_clarification" and not decision.conditions)
                if (context.owner_id is None or context.task_id is None) and not unexplained_pending:
                    # Explicit conservative uncertainty is not permission to
                    # replace it with a positive result during subject binding.
                    # A fresh current-policy unowned calculation is rebound by
                    # executing the SAME producer from raw input, not promoting
                    # its derived verdict or upgrading historical snapshots.
                    decision = assess_candidate(assessment_input(row), context.model_copy(update={
                        "owner_id": str(owner_id), "task_id": str(task_id), "catalog_revision": catalog_revision}))
            else:
                if str(row.listing_id) in supplied:
                    # A supplied old/foreign result is not a request to upgrade
                    # historical authority against today's source/context.
                    raise CandidateAssessmentConflictError("CANDIDATE_ASSESSMENT_STALE")
                # One explicit service-entry adapter; card/renderers never qualify.
                decision = decision_evidence(row, state, owner_id=owner_id,
                    task_id=task_id, catalog_revision=catalog_revision)
            decisions[str(row.listing_id)] = decision
        return decisions

    @staticmethod
    def _project_listing(row, decision, *, source_only, allow_source_pending, allow_user_pending=False):
        from api.domain.search import CandidateEligibility

        conditions = decision.conditions
        blocked = (decision.eligibility == "excluded"
                   or decision.automatic_route == "excluded_known_conflict"
                   or any(item.outcome == "conflict" for item in conditions))
        needs_user = any(item.outcome == "needs_user" for item in conditions)
        needs_source = any(item.outcome == "needs_source" for item in conditions)
        unresolved = decision.eligibility == "needs_clarification"
        if not source_only and (blocked or needs_user and not allow_user_pending
                or (unresolved and not (needs_source and allow_source_pending
                    or needs_user and allow_user_pending))):
            return None
        if source_only:
            from api.domain.rental_claim_projection import (
                project_rental_claims,
                source_inspection_listing,
            )

            return source_inspection_listing(row, project_rental_claims(row, decision))
        if needs_source or needs_user:
            return row.model_copy(update={
                "eligibility": CandidateEligibility.NEEDS_CONFIRMATION,
                "advisor_group": "pending",
                "match_reasons": (),
                "ranking_components": (),
                "advisor_evaluation": None,
                "screening": row.screening.model_copy(update={"overall_hard_outcome": "UNKNOWN"}),
            })
        return row

    @staticmethod
    def _route_deferred_preview_listing(row):
        """Restrict delivery, never re-assess or admit a candidate.

        Call only AFTER the canonical decision projection has filtered candidates.
        The original RentalDecision remains intact; pending describes this
        unfinished presentation, not a new source/offer/fit verdict.
        """
        from api.domain.search import CandidateEligibility

        return row.model_copy(update={
            "eligibility": CandidateEligibility.NEEDS_CONFIRMATION,
            "advisor_group": "pending",
            "match_reasons": (),
            "ranking_components": (),
            "advisor_evaluation": None,
            "advisor_evidence": None,
            "validated_route_evidence": None,
            "screening": row.screening.model_copy(update={"overall_hard_outcome": "UNKNOWN"}),
        })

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
        from api.domain.rental_decision import (
            ASSESSMENT_POLICY_VERSION,
            snapshot_context_identity,
        )
        catalog_current = bool(catalog_current
            and experience.binding.assessment_policy_version == ASSESSMENT_POLICY_VERSION
            and set(experience.binding.candidate_assessment_revisions) == set(experience.binding.listing_fact_revisions)
            and all(isinstance(value, str) and len(value) == 64
                and all(char in "0123456789abcdef" for char in value)
                for value in experience.binding.candidate_assessment_revisions.values())
            and experience.binding.assessment_context_identity == snapshot_context_identity(
                PreferenceState.model_validate(task.preference_state or {}), user_id, task_id, experience.binding.catalog_revision))
        from api.domain.rental_advisor import POLICY_VERSION
        if experience.advisor is not None and experience.advisor.policy_version not in {POLICY_VERSION, "conversation-agent-v1"}:
            catalog_current = False
        experience = experience.model_copy(update={"binding": experience.binding.model_copy(update={"context_current": catalog_current})})
        if experience.binding.route_policy_version == "conversation-route-observation-v1":
            from api.services.conversation_route_evidence import bound_route_records
            rows = bound_route_records(self.session,user_id=user_id,task_id=task_id,
                state=PreferenceState.model_validate(task.preference_state or {}),
                refs=experience.binding.route_evidence_revisions)
            valid = bool(rows) and len(rows)==len(experience.binding.route_evidence_revisions)
            experience = experience.model_copy(update={"binding":experience.binding.model_copy(
                update={"context_current":valid and catalog_current})})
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
        listing, route: CommuteRouteCache | None, *, route_validated=False,
        source_only=False, decision=None, route_deferred=False, source_pending_preview=False,
    ) -> RecommendationCandidate:
        from api.domain.rental_decision import assessment_is_current
        decision = decision or getattr(listing, "candidate_assessment", None)
        if not assessment_is_current(decision, listing):
            decision = None
        if source_only:
            from api.domain.rental_claim_projection import (
                SOURCE_INSPECTION_CONTEXT,
                project_rental_claims,
                source_inspection_listing,
            )

            projection = project_rental_claims(listing, decision)
            slots = projection.source_inspection_slots()
            return RecommendationCandidate(
                listing=source_inspection_listing(listing, projection),
                category="needs_confirmation", satisfied=(),
                tradeoffs=tuple(claim.text for claim in slots.conflicts),
                unknowns=(*SOURCE_INSPECTION_CONTEXT,
                          *(claim.text for claim in slots.facts)),
                next_verification=slots.next_action,
            )
        if route_deferred or source_pending_preview:
            listing = RecommendationService._route_deferred_preview_listing(listing)
        if not route_validated or route_deferred or source_pending_preview:
            route = None
        misses = []
        unknowns = list(listing.missing_fields)
        for screened in listing.screening.decisions:
            if screened.status == DecisionStatus.SOFT_MISS:
                misses.append(screened.explanation)
            elif screened.status in {
                DecisionStatus.UNKNOWN,
                DecisionStatus.UNSUPPORTED,
            }:
                unknowns.append(screened.explanation)
        satisfied = tuple(reason.explanation for reason in listing.match_reasons)
        from api.domain.rental_decision import qualified_price_for
        comparable_price = qualified_price_for(listing, decision=decision)
        names = FIELD_LABELS
        claims = assess_listing_claims(listing, decision, source_only=source_only)
        satisfied = claims.comparisons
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
                and comparable_price is not None
            ):
                misses.append(
                    f"比预算参考高 S${comparable_price.amount - Decimal(str(d.target)):g}，尚未调整你的预算。"
                )
        unknowns = list(claims.unknowns)
        if route is not None:
            # The existing DB-owned route binding is an observation authority,
            # not permission to turn a source-browse/no-op history into fit.
            # Preserve its measured reference facts even when strict typed
            # current-party qualification correctly remains unavailable.
            from api.commute.comparison import cache_itineraries, compare_itineraries
            comparison = compare_itineraries(cache_itineraries(route))
            minutes = comparison.get("median_minutes")
            if minutes is not None:
                sample = f"{comparison['option_count']}个可用方案的中位数" if comparison["option_count"] > 1 else "单方案参考"
                reference = "参考点" if (getattr(route, "evidence", None) or {}).get("destination_reference", {}).get("assumed") else "参考出行场景"
                unknowns.append(f"已查询{reference}：{sample}约{minutes:g}分钟；不据此确认当前通勤条件满足，其他时段仍待核实。")
        if not listing.advisor_evaluation and decision is None:
            unknowns.append("下一步可打开来源核对可租状态及以上待核实信息。")
        verification = "打开来源核对当前可租状态。"
        if (
            decision is None and listing.advisor_evaluation is not None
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
        if decision is not None:
            from api.domain.rental_claim_projection import project_rental_claims

            projection = project_rental_claims(listing, decision)
            if projection.decision is not None:
                verification = projection.next_verification
                misses.extend(text for outcome, text in projection.pending if outcome == 'conflict')
        if listing.ranking_components and not source_only:
            satisfied += (
                (
                    "已按你明确表达的价格优先，对同组广告月租作比较。"
                    if listing.ranking_components[0].weight == 3
                    else "已按你表达的价格偏好及当前重要度，比较同组广告月租。"
                ),
            )
        from api.domain.rental_claim_projection import project_rental_claims

        material_status = project_rental_claims(listing, decision).material_eligibility
        if source_pending_preview:
            unknowns.append('关键广告条件仍待核实；此处只比较来源事实，不认定整体匹配或找房完成。')
        if route_deferred:
            unknowns.append('按当前限制未计算通勤；通勤要求未核实，不能认定整体匹配或找房完成。')
        return RecommendationCandidate(
            listing=listing,
            category=(
                "confirmed_match"
                if listing.eligibility.value == "eligible" and not source_only
                and material_status == "no_material_blocker" and not route_deferred and not source_pending_preview
                else "needs_confirmation"
            ),
            satisfied=satisfied,
            tradeoffs=tuple(dict.fromkeys(misses)),
            unknowns=tuple(dict.fromkeys(unknowns)),
            route_evidence_id=route.id if route else None,
            route_queried_at=route.queried_at if route else None,
            why_suitable=None if route_deferred or source_pending_preview else (
                "来源表述或适用范围尚待核实，不据此确认符合你的条件。"
                if material_status in {"needs_source", "needs_user"}
                else "存在已有来源证据支持的条件冲突，不据此推荐适合。"
                if material_status == "conflict"
                else "广告资料中的可比较条件相符，当前可租状态仍待核实。"
                if listing.advisor_group == "primary"
                else "没有已知硬条件冲突，但存在明确偏好取舍。"
                if listing.advisor_group == "alternative"
                else "仅供初步核对，关键证据仍待确认。"
            )
            if listing.advisor_evaluation and not source_only
            else None,
            next_verification=verification if listing.advisor_evaluation or decision is not None else None,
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
