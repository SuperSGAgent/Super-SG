# SPEC-052 — Intelligence-ready agent foundation review

Status: initial code-grounded review; product interview in progress. First corrective batch implements truthful unmeasured rollout quality; the broader planner/memory review remains incomplete. User explicitly requested grill-me review and direct correction of architecture/implementation defects, 2026-10-20. Based on delivered M6 maina69bef3. SPEC051 lifestyle expansion remains tracked; this foundation review is not a cancellation of it.

## Confirmed objective — user4076

Super represents the renter in a find-home task: find genuinely suitable housing, not maximize transaction conversion. Advising against a rental or delaying a decision is a valid successful outcome. Owner intake remains a separate role/permission boundary. Do not optimize intelligence metrics for contact volume, recommendation volume or conversion at the expense of renter fit, constraints and evidence. Existing source/privacy/authorization boundaries remain intact.

## Preserve

Modular monolith, typed authoritative preferences and immutable source evidence, qualification/hard gates, explicit hard relaxation, tenant/task-private routes, durable bounded tools/leases/budgets/revision fences, versioned releases and protected delivery. Do not add autonomous contact/viewing/payment or paid platforms by implication. Stronger models must not become sources of facts or authorization.

## Initial findings confirmed from code

### P0: release quality observations can claim unmeasured success

`services/rollouts.py::record_observation` defaults tool_success to model success and writes hard_violation=False/unsupported_claim=False unconditionally. `domain/rollouts.py::evaluate_rollout_observations` then uses those booleans to gate release quality. A valid model JSON response is not measured tool success, zero hard-condition violations or factual grounding. Existing offline evaluations/golden cases exist; do not misdescribe the system as having no evaluation. Missing is trustworthy binding of these particular runtime quality measurements to the terminal task/result.

Required correction: preserve historical records but identify unmeasured vs independently measured dimensions; promotion fails closed when required quality evidence is absent. Record terminal tool outcome and versioned result-grounding/constraint evidence separately from generation/format success. Do not infer zero violations from no evaluator. Test missing/partial/failed/old-run/replayed metrics and existing release ownership/gate behavior. Determine migration/API/backward compatibility before code edits. This correction does not require a business permission question.

### P1: model proposal often cannot change the strategy

`services/rental_advisor.py::choose_decision` derives action/questions from deterministic options, requires proposed action to match, and renders preselected questions. Bounded proposals therefore often validate agreement rather than select a useful alternative. `domain/candidate_dialogue.py` has real candidate-aware aggregate planning and conflict logic; preserve it as a fallback and candidate evidence provider, not mislabel it a blank fixed questionnaire.

Target correction: distinguish non-negotiable fact/permission invariants from a bounded strategic action space. A model may propose a rationale and choice among server-permitted ask/search/enrich/compare/explain/abstain actions, subject to evidence, value, freshness, budget and scope checks. Backend still owns facts, candidate qualification/ordinal results and action execution. Do not merely remove checks or allow arbitrary tool calls/SQL/URLs. Material planner change requires a versioned contract, replay evaluations and bounded failure fallback before rollout.

### P1: control/turn/fact revisions are conflated

Closed preview commands are recognized only after the model extraction call. Two actual M6 controls spent2480/2678ms in chat workflow despite no preference operations. `domain/preferences.py` deliberately increments revision on every accepted turn to prevent concurrent-tab commits; that is a valid concurrency guard, not a bug to remove. Private route cache binds this same revision, so a control may invalidate otherwise unchanged factual context.

Required correction: handle only the existing closed control protocol before generation, keep ownership/replay/turn sequencing/tool governance and truthful not-called usage. Mixed semantic messages still use extraction. Investigate separate conversation fence, semantic requirement signature and evidence/catalog revision for safe cache reuse; never drop owner/query/geo/source/time fences or blindly freeze revision.

### P1/P2: outcome-driven improvement and memory boundaries need explicit contracts

Existing release/rollout/workflow events, preference state, aggregate candidate facets and golden scenarios are reusable. Current observed tests prove correctness/recovery, not human-agent decision quality. Define auditable task success, user accept/reject reasons, preference hypothesis vs confirmed fact, next-step value, cross-turn/cross-task memory consent, trace replay and representative evaluation cohorts. Do not automatically learn persistent preferences from a click or autonomously rewrite prompts/policies. No vector database/multi-agent framework is justified merely by an intelligence goal.

### Data readiness is an intelligence limit, not solved by reasoning tokens

M6 copied stock227/213published still has canonical availabilityNULL; one selected candidate had10missing/3ambiguous/1present projected fields. Source-backed geo/POI/private route now works, but model upgrades cannot verify absent double rent/occupancy/lease. SPEC051 facilities and source-backed rental quality remain necessary, evaluated separately from model reasoning.

## Interview dependency tree

1. RESOLVED: renter interests and suitable housing, not transaction conversion (user4076).
2. What observable outcome defines a useful decision and what scope is authorized at this stage? Preserve existing non-contact boundary unless explicitly changed.
3. Under partial/uncertain evidence, when should it ask the user, investigate data, present alternatives or abstain? Derive known answers from approved guide/code; ask only unresolved product choices.
4. What memory persists, with whose consent, and how are hypotheses corrected/forgotten?
5. What measured improvement justifies a new model/release/strategy and what is the latency/cost envelope?

Follow grill-me: one plain-text question at a time, recommendation included, wait for response. Do not ask the user to answer things the repository can establish. Root objective is resolved; user4084 approved the second question: reuse confirmed long-term preferences with edit/forget control, reconfirm task-temporary conditions and keep hypotheses separate. Implementation is scoped by SPEC053. This SPEC is not an approved final target architecture. Direct technical corrections proceed independently, without repeated approval requests.

## First corrective batch contract

- Migration0041 after verified0040 preserves the three legacy quality booleans in audit JSON, then marks assumed success/zero-violation dimensions NULL. Reported historical tool failures/violations remain conservatively blocking, never erased. Remove database/ORM success defaults. Legacy history must not silently become positive measured evidence.
- Generation/structured success remains a separate measurement. A model timeout is not evidence that a tool executed and failed; a valid JSON response is not successful tool execution. No current runtime writer fabricates hard/grounding quality.
- Gate metrics expose measured/unmeasured counts and nullable rates/counts. Unknown is neither success nor a measured zero violation. Strict boolean values only; missing/string/truthy impostors do not pass.
- Shadow explicitly measures generation/format/latency plus the pre-existing offline qualification, not unexecuted target tools or task safety. Any known violation blocks even shadow. Canary/production progression requires complete measured execution/safety/grounding quality and fails closed otherwise.
- This batch does not invent an outcome evaluator just to make promotion pass. The subsequent terminal-tool and result-quality evaluator must bind to the target release/run/version, including failure and replay coverage; until then production advancement may correctly remain blocked. Current active release/task state is not rolled back.
- Downgrade refuses populated quality evidence rather than replacing unknowns with success/zero. Empty roundtrip is supported; original business database is never migrated.

## Confirmed interview follow-through

User4084 approved explicit controllable long-term memory (SPEC053 / PR120 delivered). The subsequent reply approved listing-specific rejection with optional reasons, no broader preference inference and no automatic long-term learning (SPEC054). These bounded corrections precede the remaining planner/control/evaluator work; no claim of a completed strategy or self-improvement loop.
