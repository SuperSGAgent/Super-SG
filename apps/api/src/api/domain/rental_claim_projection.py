"""Read-only advertisement facts and applicability, bound to one observation.

This is presentation, not admission: a reported term never establishes vacancy
or changes the canonical compatibility outcome. No model or provider is involved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from api.domain.rental_constraint_presentation import constraint_presentations
from api.domain.rental_decision import (
    SOURCE_POLICY_RESTRICTIONS,
    RentalCondition,
    RentalDecision,
    _asserted_source_clause,
    source_condition_matches,
)

FIELD_TOPICS = {
    "cooking_allowed": "cooking",
    "policy.cooking": "cooking",
    "landlord_resident": "landlord_resident",
    "private_bathroom": "private_bathroom",
    "policy.visitors": "visitors",
    "lease.term": "lease",
}
TOPIC_LABELS = {
    "cooking": "做饭政策",
    "landlord_resident": "屋主同住条件",
    "private_bathroom": "独立卫生间",
    "visitors": "访客要求",
    "lease": "租期",
    "occupant_gender": "入住者性别",
    "tenant_qualification": "入住资格",
    "overnight_visitors": "访客留宿",
    "pets": "宠物要求",
    "smoking": "吸烟限制",
    "aircon": "空调使用说明",
    "source_tag": "来源标签",
}


def source_field_label(field):
    if field == "title":
        return "标题"
    if field == "description":
        return "正文"
    if field.startswith("tags.") or ".tags." in field:
        return "来源标签"
    return "来源记录"


_SOURCE_NUMERIC_TOKEN = re.compile(r"\d+(?:[,.，]\d+)*")
_SOURCE_CLAUSE = re.compile(r"[\s\S]+")


def source_clauses(source):
    """Original source matches, with numeric grouping distinct from clauses.

    Preserve commas inside continuous numeric spellings, even malformed or
    ambiguous grouping; adjacent punctuation still separates source terms. Matching against the unmodified input retains
    absolute source offsets, whitespace, party/amount/period and raw spelling.
    This is source presentation authority, not a user-intent or price parser.
    """
    numeric_commas = {
        index
        for number in _SOURCE_NUMERIC_TOKEN.finditer(source)
        for index in range(number.start(), number.end())
        if source[index] in ",，"
    }
    start = 0
    for separator in re.finditer(r"[，,。；;\n]", source):
        if separator.start() in numeric_commas:
            continue
        if separator.start() > start:
            clause = _SOURCE_CLAUSE.match(source, start, separator.start())
            assert clause is not None
            yield clause
        start = separator.end()
    if start < len(source):
        clause = _SOURCE_CLAUSE.match(source, start)
        assert clause is not None
        yield clause


def condition_topic(condition):
    return (
        FIELD_TOPICS.get(condition.field, condition.topic)
        if condition.topic == "required_source_evidence"
        else FIELD_TOPICS.get(condition.topic, condition.topic)
    )


@dataclass(frozen=True)
class AdvertisedTerm:
    topic: str
    quote: str
    field: str
    reference: str
    span: tuple[int, int] | None
    scope: Literal["selected_room", "unresolved_offer"]
    value: str | None = None

    @property
    def text(self):
        scope = "（具体房间归属待核实）" if self.scope == "unresolved_offer" else ""
        return (
            f"广告注明{TOPIC_LABELS.get(self.topic, self.topic)}：{self.quote}{scope}。"
        )


@dataclass(frozen=True)
class PurposeClaim:
    """Internal presentation authority; never a new public DTO or admission."""

    kind: Literal["source_fact", "compatibility", "source_conflict_diagnostic"]
    text: str
    evidence: tuple[AdvertisedTerm, ...] = ()


@dataclass(frozen=True)
class TopicMaterialState:
    """Presentation disposition, never a replacement for canonical admission.

    A canonical conflict describes the evaluator's conclusion. Calling it a
    proven source restriction additionally requires an exact applicable source
    occurrence and no contradictory source report for that topic.
    """

    topic: str
    outcome: Literal["conflict", "needs_source", "needs_user"]
    reason: Literal["canonical_condition", "contradictory_source_reports",
                    "unverified_source_occurrence", "unresolved_offer_scope"]
    evidence: tuple[AdvertisedTerm, ...]
    conditions: tuple[RentalCondition, ...] = ()

    def quote(self, *, chinese=True):
        return min((term.quote for term in self.evidence), key=lambda text: (
            not any('\u3400' <= char <= '\u9fff' for char in text) if chinese else
            any('\u3400' <= char <= '\u9fff' for char in text), len(text)), default='')


SOURCE_INSPECTION_CONTEXT = (
    "当前是否仍可租、能否按期入住，尚无房东或经纪的最新确认。",
    "仅按明确要求核对广告原文；以下为来源记录，不作适合推荐。",
)


@dataclass(frozen=True)
class SourceInspectionSlots:
    """One final-card owner per typed claim, regardless of rendered wording."""

    facts: tuple[PurposeClaim, ...]
    conflicts: tuple[PurposeClaim, ...]
    next_action: str


@dataclass(frozen=True)
class RentalClaimProjection:
    listing_id: str
    observation_id: str
    terms: tuple[AdvertisedTerm, ...]
    decision: RentalDecision | None
    source_terms: tuple[AdvertisedTerm, ...] = ()

    @property
    def conflicted_topics(self):
        return frozenset(
            topic for topic in {term.topic for term in self.source_terms}
            if len({term.value for term in self.source_terms
                    if term.topic == topic and term.value is not None}) > 1
        )

    @property
    def topic_material_states(self):
        """One source-validated topic disposition for every presentation sink."""
        states = []
        for group in constraint_presentations(self.decision) if self.decision else ():
            topic = (condition_topic(group.conditions[0])
                if group.topic.startswith('required_source_evidence') else
                FIELD_TOPICS.get(group.topic, group.topic))
            evidence = tuple(term for term in self.terms if term.topic == topic and any(
                (term.reference, term.field, term.span, term.quote)
                == (item.reference, item.field, item.span, item.quote)
                for item in group.conditions))
            outcome, reason = group.outcome, 'canonical_condition'
            if topic in {'monthly_budget', 'party_monthly_price'} and outcome == 'pass' and self.decision.qualified_monthly_price is None:
                outcome, reason = 'needs_source', 'current_party_price_unverified'
            if topic in self.conflicted_topics:
                outcome, reason = 'needs_source', 'contradictory_source_reports'
                evidence = tuple(t for t in self.source_terms if t.topic == topic)
            elif outcome in {'conflict', 'needs_user'} and topic not in {'monthly_budget', 'commute'}:
                if not evidence:
                    outcome, reason = 'needs_source', 'unverified_source_occurrence'
                elif all(term.scope != 'selected_room' for term in evidence):
                    outcome, reason = 'needs_source', 'unresolved_offer_scope'
            state = TopicMaterialState(topic, outcome, reason, evidence, group.conditions)
            same = next((i for i, prior in enumerate(states)
                         if (prior.topic, prior.outcome, prior.reason) == (topic, outcome, reason)), None)
            if same is None:
                states.append(state)
            else:
                prior = states[same]
                states[same] = TopicMaterialState(topic, outcome, reason,
                    tuple(dict.fromkeys((*prior.evidence, *evidence))),
                    tuple(dict.fromkeys((*prior.conditions, *group.conditions))))
        # Source disagreement is still material when the evaluator happened to
        # emit only pass conditions. It grants neither permission nor a fit.
        for topic in sorted(self.conflicted_topics):
            if not any(state.topic == topic for state in states):
                states.append(TopicMaterialState(topic, 'needs_source',
                    'contradictory_source_reports',
                    tuple(t for t in self.source_terms if t.topic == topic)))
        # An asserted pass also cannot establish a personal source-policy fit
        # from a foreign/missing occurrence. Numeric price/route proofs have
        # their own authorities and are not re-evaluated by this presentation.
        for condition in self.decision.conditions if self.decision else ():
            topic = condition_topic(condition)
            if (condition.outcome == 'pass' and condition.result_basis == 'source_predicate_match' and topic in TOPIC_LABELS
                    and not any(state.topic == topic for state in states)
                    and not any(term.topic == topic and any(
                        item.outcome == 'pass' and item.result_basis == 'source_predicate_match'
                        and (term.reference, term.field, term.span, term.quote)
                            == (item.reference, item.field, item.span, item.quote)
                        for item in self.decision.conditions) for term in self.terms)):
                states.append(TopicMaterialState(topic, 'needs_source',
                    'unverified_source_occurrence', (), (condition,)))
        return tuple(states)

    @property
    def material_eligibility(self):
        outcomes = {state.outcome for state in self.topic_material_states}
        return ('conflict' if 'conflict' in outcomes else
                'needs_source' if 'needs_source' in outcomes else
                'needs_user' if 'needs_user' in outcomes else 'no_material_blocker')

    @property
    def validated_pass_terms(self):
        blocked = {state.topic for state in self.topic_material_states}
        return tuple(term for term in self.terms
            if self.decision and term.topic not in blocked and any(
                condition.outcome == 'pass' and condition.result_basis == 'source_predicate_match'
                and (term.reference, term.field, term.span, term.quote)
                    == (condition.reference, condition.field, condition.span, condition.quote)
                for condition in self.decision.conditions))

    def feature_publication_status(self, feature, status, *, evidence=()):
        """Restrict a produced room fact for prose; never assess candidate fit.

        Raw ledgers and exact source quotations remain intact. An independently
        computed comfort summary cannot override this same source's existing
        conflict or borrow another room's unresolved evidence.
        """
        topic = {'air_conditioning': 'aircon'}.get(feature, feature)
        if topic in self.conflicted_topics:
            return 'conflict'
        if status not in {'present', 'absent'}:
            return status
        if any(item.topic == topic and item.reason in {
                'unresolved_offer_scope', 'unverified_source_occurrence'}
                for item in self.topic_material_states):
            return 'unknown'
        if evidence and not any(getattr(item, 'scope', 'selected_room') == 'selected_room'
                                for item in evidence):
            return 'unknown'
        return status

    def conflict_text(self, topic, *, chinese=True, seen_occurrences=None):
        terms = tuple(dict.fromkeys((t.field, t.span, t.quote, t.scope)
            for t in self.source_terms if t.topic == topic))
        seen = seen_occurrences if seen_occurrences is not None else set()
        fragments = []
        for field, span, quote, scope in terms:
            key = (field, span, quote, scope)
            label = source_field_label(field) if chinese else (
                'body' if field == 'description' else 'title' if field == 'title' else
                'source tag' if field.startswith('tags.') or '.tags.' in field else 'source record')
            if key in seen:
                fragments.append(f'{source_field_label(field)}同一处原文已在上方引述' if chinese else
                    f'The same {label} occurrence is quoted above')
            else:
                fragments.append(f'{source_field_label(field)}原文“{quote}”' if chinese else
                    f'{label}: “{quote}”')
                seen.add(key)
        if chinese:
            return (f"广告来源表述冲突（{TOPIC_LABELS.get(topic, topic)}）："
                + '；'.join(fragments)
                + '。各来源/房间适用范围待核对，具体房间归属待核实，不据此确定政策。')
        return (f'Conflicting source reports ({topic}): ' + '; '.join(fragments)
            + '. Verify the source reports and the applicable room; this establishes neither permission nor suitability. ')

    def conflict_diagnostics(self, *, chinese=True):
        """Topic labels retain shared complete source occurrences only once."""
        seen = set()
        topics = tuple(dict.fromkeys(t.topic for t in self.source_terms if t.topic in self.conflicted_topics))
        return tuple(self.conflict_text(topic, chinese=chinese, seen_occurrences=seen) for topic in topics)

    def diagnostic_texts(self, *, chinese=True, historical=False, outcomes=None):
        """Complete validated clauses, with source uncertainty before fit claims."""
        labels = {'cooking': ('做饭条件', 'cooking terms'),
            'landlord_resident': ('屋主同住条件', 'owner co-residence'),
            'occupant_gender': ('入住者性别限制', 'occupant gender restriction'),
            'tenant_qualification': ('入住资格', 'tenant eligibility'),
            'occupants': ('入住人数限制', 'occupancy restriction'),
            'commute': ('通勤硬限制', 'hard commute limit'),
            'monthly_budget': ('预算上限', 'budget ceiling')}
        texts = []
        conflicts_emitted = False
        for state in self.topic_material_states:
            if outcomes is not None and state.outcome not in outcomes:
                continue
            if state.reason == 'contradictory_source_reports':
                if not conflicts_emitted:
                    texts.extend(self.conflict_diagnostics(chinese=chinese))
                    conflicts_emitted = True
                continue
            name = labels.get(state.topic, (TOPIC_LABELS.get(state.topic, '广告适用条款'), state.topic))[0 if chinese else 1]
            if state.outcome == 'conflict':
                if historical:
                    text = (f'{name}当时与已接受条件冲突，不是当前适合结论。' if chinese else
                        f'{name} conflicted with the requirements accepted then; this is not a current suitability conclusion. ')
                else:
                    text = (f'{name}与实际入住条件不符，不能作为适合你的选项。' if chinese else
                        f'{name} conflicts with your actual requirements; not a suitable option. ')
            elif state.reason in {'unverified_source_occurrence', 'unresolved_offer_scope'}:
                text = (f'{name}的来源依据或房间适用范围尚未核实，不能据此确定冲突或认定适合。' if chinese else
                    f'The source evidence or room applicability for {name} remains unverified; neither a confirmed conflict nor suitability is established. ')
            else:
                text = (f'{name}尚未核实，不能据此认定适合。' if chinese else
                    f'{name} remains unverified; this does not establish suitability. ')
            quote = state.quote(chinese=chinese)
            if quote and state.topic not in {'monthly_budget', 'commute'}:
                text += (f'规定原话：“{quote}”。' if chinese else f'Source rule: “{quote}”. ')
            texts.append(text)
        return tuple(texts)

    def for_purpose(self, purpose: Literal["source_inspection", "personal_comparison"]):
        """Select by typed authority, not wording, slot names or disclaimers."""
        claims = []
        seen_conflicts = set()
        for topic in dict.fromkeys(term.topic for term in self.source_terms):
            terms = tuple(t for t in self.source_terms if t.topic == topic)
            if topic in self.conflicted_topics:
                claims.append(PurposeClaim(
                    "source_conflict_diagnostic", self.conflict_text(topic, seen_occurrences=seen_conflicts), terms,
                ))
            else:
                claims.extend(PurposeClaim(
                    "source_fact",
                    f"广告原文（{source_field_label(t.field)}，{TOPIC_LABELS.get(topic, topic)}）：“{t.quote}”。",
                    (t,),
                ) for t in terms)
        if self.decision:
            for condition in self.decision.conditions:
                topic = condition_topic(condition)
                if (condition.outcome == "needs_source" and topic in TOPIC_LABELS
                        and not any(t.topic == topic for t in self.source_terms)):
                    claims.append(PurposeClaim(
                        "source_fact",
                        f"{TOPIC_LABELS[topic]}尚缺少已核实的广告原文依据；请核对来源。",
                    ))
        if purpose == "personal_comparison":
            claims.extend(PurposeClaim("compatibility", text)
                          for _, text in self.pending)
        return tuple(claims)

    def source_inspection_slots(self):
        claims = self.for_purpose("source_inspection")
        facts = tuple(claim for claim in claims if claim.kind == "source_fact")
        conflicts = tuple(claim for claim in claims
                          if claim.kind == "source_conflict_diagnostic")
        return SourceInspectionSlots(
            facts=facts, conflicts=conflicts,
            next_action=(
                "请向发布方核对来源表述差异及对应房间的适用政策。"
                if conflicts else
                "请核对广告原文及来源适用范围；当前可租状态及最终合同条款仍需向发布方确认。"
            ),
        )

    def owns_field(self, field):
        topic = FIELD_TOPICS.get(field, field)
        return any(term.topic == topic for term in self.terms) or bool(
            self.decision
            and any(
                condition_topic(c) == topic or c.field == field
                for c in self.decision.conditions
            )
        )

    @property
    def ordinary_fact_terms(self):
        """Collapse equivalent owner predicates, never the original ledger.

        Bare bilingual body/tag aliases carry the same typed value. A qualified
        occurrence supersedes a bare alias, but distinct qualified clauses are
        retained verbatim: time, fees and unrecognized conditions cannot vanish.
        Unresolved room scopes are deliberately not merged.
        """
        rest, owners = [], {}
        for term in self.terms:
            if term.topic == 'landlord_resident':
                # Structured advertisement bullets are separate predicates, not
                # a single longer owner condition. Reuse an exact contained
                # occurrence only when it is the entire owner bullet; qualifiers
                # within that bullet (time/fee/exception) still remain intact.
                peer = next((other for other in self.terms
                    if other.topic == term.topic and other.field == term.field
                    and other.scope == term.scope and other.span and term.span
                    and term.span[0] <= other.span[0] <= other.span[1] <= term.span[1]
                    and any(part.group().strip() == other.quote.strip()
                        for part in re.finditer(r'[^✔✅❌•]+', term.quote))), None)
                if peer is not None:
                    term = peer
            if term.topic != 'landlord_resident' or term.scope != 'selected_room':
                rest.append(term)
                continue
            values = {source.value for source in self.source_terms
                if source.topic == term.topic and source.field == term.field
                and source.span and term.span
                and source.span[0] <= term.span[0] <= term.span[1] <= source.span[1]
                and source.value is not None}
            if len(values) != 1:
                rest.append(term)
                continue
            owners.setdefault(values.pop(), []).append(term)
        bare = re.compile(
            r"(?:无|没有)(?:屋主|房东)(?:同住)?|(?:屋主|房东)不(?:居)?住|"
            r"no (?:live[- ]in )?(?:landlord|owner)|"
            r"(?:(?:与|和)(?:女|男)?(?:屋主|房东)(?:1对1)?)?同住|(?:屋主|房东)同住|"
            r"living with (?:(?:a |one |1:1 )?(?:female |male )?)(?:landlord|owner)|live[- ]in (?:owner|landlord)",
            re.IGNORECASE)
        for terms in owners.values():
            qualified = [term for term in terms
                if not bare.fullmatch(term.quote.strip(' 。.,，;；'))]
            if qualified:
                # Contained shorter evidence is an alias, not another condition.
                rest.extend(term for term in qualified if not any(
                    other is not term and other.field == term.field
                    and other.span[0] <= term.span[0] and term.span[1] <= other.span[1]
                    and other.span != term.span for other in qualified))
            else:
                rest.append(max(terms, key=lambda term: len(term.quote)))
        return tuple(dict.fromkeys(rest))

    @property
    def facts(self):
        # Personal cards put unresolved source reports in their pending slot,
        # never simultaneously in satisfied facts. Source inspection retains
        # its separate conflict/fact partition and complete original evidence.
        return tuple(dict.fromkeys(term.text for term in self.ordinary_fact_terms
            if term.topic not in self.conflicted_topics))

    @property
    def pending(self):
        items = []
        for state in self.topic_material_states:
            topic = state.topic
            if state.reason == "contradictory_source_reports":
                items.append(("needs_source", self.conflict_text(topic)))
                continue
            label = TOPIC_LABELS.get(topic, "硬条件对应的广告依据" if topic.startswith("required_source_evidence") else "房源适用条件")
            quote = state.quote()
            if state.reason in {"unverified_source_occurrence", "unresolved_offer_scope"}:
                items.append(("needs_source",
                    f"{label}的同源条件依据或房间适用范围尚未核实；请先核对对应广告原文及适用范围。"))
                continue
            if state.outcome == "needs_user":
                if quote:
                    text = f"广告的{label}已有说明；尚需你确认是否接受或提供实际入住者信息。"
                else:
                    # Admission keeps the stored applicability ledger, but a
                    # same-observation identity is not a known source condition.
                    # Verify the source before asking for personal eligibility.
                    text = f"{label}的同源条件依据尚未核实；请先核对对应广告原文及适用范围。"
            elif state.outcome == "conflict":
                text = f"广告的{label}与当前入住要求冲突。"
            elif any(term.topic == topic for term in self.terms):
                text = (
                    f"广告已有{label}记录；具体适用范围或与当前要求的兼容性仍待核实。"
                )
            else:
                text = f"{label}尚缺少明确的来源依据，需要向来源方核实。"
            if quote:
                text += f"（广告原文：{quote}）"
            items.append((state.outcome, text))
        return tuple(dict.fromkeys(items))

    @property
    def next_verification(self):
        pending = self.pending
        if pending:
            return pending[0][1]
        return "请向房东或经纪确认当前可租状态、入住日期及最终合同条款；广告记录不是最新确认。"


def project_rental_claims(row, decision=None):
    """Consume the validated decision, retaining each literal evidence occurrence.

    Foreign decisions are not usable evidence. Raw auxiliary terms are quoted,
    never promoted to user compatibility; ambiguous room/offer scope is explicit.
    """
    lid, oid = str(row.listing_id), str(row.observation_id)
    if decision is not None and (
        decision.listing_id != lid or decision.observation_id != oid
    ):
        decision = None
    evidence = getattr(row, "advisor_evidence", None)
    sources = [
        (field, getattr(row, field, None) or "") for field in ("title", "description")
    ]
    sources += [(tag.field, tag.quote) for tag in getattr(evidence, "source_tags", ())]
    from api.domain.rental_room_facets import ROOMS

    text = "\n".join(source for _, source in sources)
    multiple_rooms = sum(
        bool(re.search(pattern, text, re.IGNORECASE)) for pattern in ROOMS.values()
    ) > 1 or bool(
        re.search(
            r"另有|另外(?:一间|有)|还有(?:一间|普通房|主人房)|also available",
            text,
            re.IGNORECASE,
        )
    )
    scope = (
        "unresolved_offer"
        if multiple_rooms
        or (evidence and (evidence.multiple_addresses or evidence.privacy_conflict))
        or (
            decision
            and any(
                o.accommodation_scope == "unresolved_within_advertisement"
                for o in decision.offers
            )
        )
        else "selected_room"
    )
    terms = []
    if decision:
        for condition in decision.conditions:
            if (
                condition.quote
                and condition.reference == f"observation:{oid}:{condition.field}"
            ):
                source = next(
                    (text for field, text in sources if field == condition.field), None
                )
                if (
                    source is not None
                    and condition.span is not None
                    and source[slice(*condition.span)] == condition.quote
                ):
                    terms.append(
                        AdvertisedTerm(
                            condition_topic(condition),
                            condition.quote,
                            condition.field,
                            condition.reference,
                            condition.span,
                            scope,
                        )
                    )
    # Auxiliary facts are literal clauses, not a second compatibility evaluator.
    # Keeping the complete lease clause preserves options, minima and maxima.
    patterns = {
        "lease": r"租期|租约|最短.*租|至少.*租|minimum.*lease|lease|tenancy",
        "landlord_resident": r"(?:无|没有)(?:屋主|房东)|(?:屋主|房东)不(?:居)?住|no (?:live[- ]in )?(?:landlord|owner)",
        "cooking": r"(?:可(?:以)?|能|允许)(?:正常|炒菜)?(?:小煮|煮饭|做饭|煮)|cooking (?:is )?allowed|can cook|light cooking",
    }
    for field, source in sources:
        for clause in source_clauses(source):
            # Keep exact source bytes: whitespace is part of the occurrence,
            # and removing it would make the retained span point elsewhere.
            quote = clause.group()
            for topic, pattern in patterns.items():
                match = re.search(pattern, quote, re.IGNORECASE)
                if not match or not _asserted_source_clause(
                    source, clause.start(), clause.end()
                ):
                    continue
                if topic == "lease" and not re.search(
                    r"\d|年|月|year|month|flexible", quote, re.IGNORECASE
                ):
                    continue
                # Never read the positive substring inside a negative statement.
                if topic == "cooking" and re.search(
                    r"(?:不|不能|不可|不可以|not|no)\s*$",
                    quote[: match.start()],
                    re.IGNORECASE,
                ):
                    continue
                terms.append(
                    AdvertisedTerm(
                        topic,
                        quote,
                        field,
                        f"observation:{oid}:{field}",
                        clause.span(),
                        scope,
                    )
                )
    return RentalClaimProjection(
        lid, oid, tuple(dict.fromkeys(terms)), decision,
        _source_terms(sources, oid, scope),
    )


def _source_terms(sources, oid, scope):
    """Read source occurrences independently of a user's requirements.

    Opposite policy reports are diagnostic evidence, not a second suitability
    evaluator. Exact clauses retain party/price/period and time-use restrictions.
    """
    policies = {
        "cooking": (
            r"不(?:可以|能|可|准|允许)?(?:煮饭|做饭|烹饪|煮)|禁煮|禁止(?:煮饭|做饭)|no cooking|cooking (?:is )?not allowed",
            r"可(?:以)?(?:正常)?(?:炒菜做饭|小煮|煮饭|做饭|煮)|允许.{0,3}煮|can cook|cooking (?:is )?allowed|light cooking",
        ),
        "landlord_resident": (
            r"(?:无|没有)(?:屋主|房东)|no (?:live[- ]in )?(?:landlord|owner)",
            r"(?:与|和).{0,5}(?:屋主|房东).{0,8}同住|(?:屋主|房东)同住|living with.{0,12}(?:landlord|owner)|live[- ]in (?:owner|landlord)",
        ),
        "occupant_gender": (
            r"(?:只限|仅限|限|招).{0,5}(?:女生|女性)|female(?: tenants?)? only",
            r"(?:只限|仅限|限|招).{0,5}(?:男生|男性)|(?<!fe)male(?: tenants?)? only",
        ),
        "aircon": (r"无空调|没有冷气|无冷气|no aircon", r"有空调|包空调|空调房|冷气\(|冷气（|includes aircon"),
    }
    # Same admitted literal restriction patterns and original-source matcher as
    # canonical conditions; permissions here are source facts, never fit rules.
    permissions = {
        'pets': r'(?:允许|可以|可|能)(?:养|带)宠物|pets? (?:are )?(?:allowed|welcome)|pet[- ]friendly',
        'visitors': r'(?:允许|可以带|可带|可接待)(?:访客|朋友)|visitors (?:are )?(?:allowed|welcome)|guests (?:are )?allowed',
        'smoking': r'(?:允许|可以|可|能)(?:吸烟|抽烟)|smoking (?:is )?allowed|smokers? welcome',
        'overnight_visitors': r'(?:允许|可以|可)(?:访客|朋友|客人)?(?:过夜|留宿)|overnight (?:guests?|visitors?) (?:are )?(?:allowed|welcome)',
    }
    policies.update((topic, (negative, permissions[topic]))
        for topic, negative in SOURCE_POLICY_RESTRICTIONS.items())
    from api.domain.rental_followthrough import nonactual_request_scope
    terms = []
    for field, source in sources:
        hits = {(topic, value): tuple(source_condition_matches(pattern, source))
            for topic, patterns in policies.items()
            for value, pattern in zip(('negative', 'positive'), patterns, strict=True)}
        for clause in source_clauses(source):
            quote = clause.group()
            if not _asserted_source_clause(source, clause.start(), clause.end()):
                continue
            topics = []
            for topic, (negative, positive) in policies.items():
                if topic not in SOURCE_POLICY_RESTRICTIONS:
                    # Preserve existing clause-bounded cooking/gender/owner/
                    # aircon reports; broad gender expressions must not span
                    # an earlier independent occupancy clause.
                    if re.search(negative, quote, re.IGNORECASE):
                        topics.append((topic, 'negative'))
                    elif re.search(positive, quote, re.IGNORECASE):
                        topics.append((topic, 'positive'))
                    continue
                # New policy read-facts additionally retain the existing generic
                # example/conditional provenance fence, without changing the
                # canonical literal restriction matcher or personal admission.
                if topic in SOURCE_POLICY_RESTRICTIONS and nonactual_request_scope(quote):
                    continue
                for value in ('negative', 'positive'):
                    if any(clause.start() <= match.start() < match.end() <= clause.end()
                            for match in hits[(topic, value)]):
                        topics.append((topic, value))
                # Both actual polarities in one original clause are retained.
                # A negated inner permission is excluded by the shared matcher;
                # unknown mention-only terms never count as an opposite proof.
            for topic, pattern in {
                "报价及人数": r"\$|月租|一个月|每月|/月|\d.{0,5}(?:pax|入住|人住)|限.{0,4}人|single occupancy",
                "lease": r"租期|租约|长住|lease|tenancy",
                "visitors": r"访客|外人|visitors?|overnight",
                "pets": r"宠物|pets?",
                "smoking": r"抽烟|吸烟|smok",
                "入住及登记限制": r"入住|住入|报.{0,4}地址|制造业|合法人数|押金|预付|deposit|advance rental",
            }.items():
                if (not any(t == topic for t, _ in topics)
                        and re.search(pattern, quote, re.IGNORECASE)):
                    topics.append((topic, None))
            for topic, pattern in {
                "aircon": r"空调|冷气|aircon",
                "cooking": r"小煮|煮饭|做饭|煎炒炸|cooking",
            }.items():
                if (not any(t == topic for t, _ in topics)
                        and re.search(pattern, quote, re.IGNORECASE)):
                    topics.append((topic, None))
            if not topics and field not in {"title", "description"}:
                topics.append(("source_tag", None))
            for topic, value in topics:
                terms.append(AdvertisedTerm(topic, quote, field,
                    f"observation:{oid}:{field}", clause.span(), scope, value))
    return tuple(dict.fromkeys(terms))


def source_inspection_listing(row, projection):
    """Neutralize derived compatibility only, in an immutable read-time copy.

    Literal title/body, source fields, tags and offer receipts are retained.
    A bare single-room UI monthly amount cannot stand in for an explicitly
    different-party/mixed offer; the original quoted party/price remains in
    source facts and the raw advertisement, never rewritten in storage.
    """
    from decimal import Decimal

    from api.domain.normalization import FieldStatus
    from api.domain.search import CandidateEligibility

    fields = dict(row.field_statuses)
    changes = {}
    conflict_fields = {
        "cooking": "cooking_allowed", "landlord_resident": "landlord_resident",
        "occupant_gender": None,
    }
    for topic in projection.conflicted_topics:
        field = conflict_fields.get(topic)
        if field:
            changes[field] = None
            fields[field] = FieldStatus.AMBIGUOUS
    from api.domain.advertised_offers import advertised_offers

    offers = advertised_offers(
        f"{row.title or ''}\n{row.description or ''}",
        multiple_addresses=bool(row.advisor_evidence
                                and row.advisor_evidence.multiple_addresses),
    )
    if offers and (any(offer.occupants not in {None, 1} for offer in offers)
                   or len({offer.monthly_total for offer in offers}) > 1):
        changes["monthly_rent_sgd"] = None
        fields["monthly_rent_sgd"] = FieldStatus.AMBIGUOUS
    return row.model_copy(update={
        **changes, "field_statuses": fields,
        "eligibility": CandidateEligibility.NEEDS_CONFIRMATION,
        "advisor_group": "pending", "match_reasons": (),
        "hard_failure_reasons": (), "missing_fields": (),
        "deterministic_score": Decimal(0), "ranking_components": (),
        "ranking_policy_version": None, "advisor_evaluation": None,
        "screening": row.screening.model_copy(update={
            "decisions": (), "overall_hard_outcome": "UNKNOWN",
            "soft_summary": {key: 0 for key in row.screening.soft_summary},
        }),
    })
