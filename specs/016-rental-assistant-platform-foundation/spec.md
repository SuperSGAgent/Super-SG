# SPEC-016 — Rental Assistant Platform Foundation

## Status

- Product status: **M00 BASELINE CONTRACT**
- Execution status: **M00 IMPLEMENTED; M01–M10 NOT IMPLEMENTED BY THIS SPEC**
- Architecture: modular monolith with Web, API, and Worker runtime roles
- Risk: **R2 — cross-cutting state, model, search, and external-provider boundary**

## Objective

Establish the executable contract for evolving Super SG's rental assistant into a progressively searching, evidence-grounded recommendation system whose business state, permissions, and deterministic decisions remain stable when the language model or model customization changes.

This SPEC freezes the invariants, scenarios, metrics, delivery order, and decision gates needed before product code is changed. It does not itself implement the later modules.

## Scope

- Define the authority boundary between browser, API, database, Worker, deterministic services, and language models.
- Define server-authoritative preference patches, candidate eligibility, tool, release, asynchronous-result, and evidence contracts.
- Record recommended defaults separately from unresolved product choices.
- Establish redacted golden scenarios with machine-checkable expected state, eligibility, evidence, and failure behavior.
- Establish a reproducible baseline method and prohibit presenting unversioned historical evaluations as current results.
- Define the dependency sequence M00 through M10 and the gate for moving to M01.

## Architecture Decision

The first production shape remains a modular monolith:

```text
Next.js Web / Admin
        |
        | authenticated same-origin API + resumable events
        v
FastAPI application
  - conversation state
  - bounded orchestration
  - catalog/search/eligibility
  - enrichment and commute
  - model runtime adapters
  - governance/audit/evaluation
        |
        v
PostgreSQL/PostGIS + object storage
        |
        v
Worker processes using isolated queues and resource budgets
```

Modules are code boundaries, not separate deployable services. New infrastructure requires measured evidence and a separate ADR.

## Authority and Invariants

- **INV-016-001:** PostgreSQL is the authority for user task state. Browser storage is only a recoverable experience cache.
- **INV-016-002:** A model proposes typed preference operations; it never replaces the full authoritative state. Omission never means deletion.
- **INV-016-003:** A preference operation must carry a base revision and message evidence. The API validates ownership, field, type, revision, and allowed transition before commit.
- **INV-016-004:** Eligibility is deterministic and is one of `eligible`, `ineligible`, or `needs_confirmation`. Unknown or conflicting hard facts never silently pass.
- **INV-016-005:** Only approved, published, currently visible listings may be recommended. Visibility is checked again before presentation.
- **INV-016-006:** Listing, POI, route, and provider content is untrusted data and cannot grant tools, change policy, or instruct the orchestrator.
- **INV-016-007:** The browser and model never receive provider secrets, database credentials, arbitrary SQL, arbitrary URL fetch, administrator tools, or an authoritative `owner_id` parameter.
- **INV-016-008:** Model, behavior, and policy profiles are independently versioned and combined into an immutable `AgentRelease` for a turn.
- **INV-016-009:** A running turn is pinned to one release. Default release changes affect new tasks unless an explicit, audited migration occurs at a turn boundary.
- **INV-016-010:** Fallback is allowed only to a model qualified for the same role and data-egress policy; actual model, release, reason, latency, and usage are recorded.
- **INV-016-011:** Every async result is bound to `task_id`, `turn_id`, `preference_revision`, and `release_id`. A stale result may warm a reusable cache but cannot overwrite the current recommendation.
- **INV-016-012:** Facts carry source, evidence reference, observed/calculated time, freshness, and explicit `unknown`, `stale`, `partial`, or `failed` states.
- **INV-016-013:** Straight-line, walking, and public-transport measurements remain distinct. A missing route is never represented as zero travel time.
- **INV-016-014:** Hard filtering occurs before bounded candidate enrichment. A pre-filter SQL limit must not define the universe from which hard-condition matches are found.
- **INV-016-015:** Consequential writes are idempotent, auditable, owner-scoped, and safe under retries and concurrent revisions.
- **INV-016-016:** Existing SPEC-001 through SPEC-015 identity, observation, Review, publication, authentication, and shortlist contracts remain compatible unless a later approved SPEC explicitly supersedes them.
- **INV-016-017:** No paid external dependency, production credential, destructive reset, or production configuration change is introduced without current-session authorization.

## Typed Contract Baseline

### Preference patch

```json
{
  "schema_version": "1",
  "base_revision": 7,
  "operations": [
    {
      "op": "set",
      "field": "budget.max_monthly_sgd",
      "value": 1000,
      "strength": "hard",
      "source_message_id": "msg-008"
    }
  ],
  "clarifications": []
}
```

Allowed operation classes are `set`, `remove`, and `clarify`. `remove` requires explicit user evidence. Unsupported or ambiguous values become clarifications rather than invented state.

### Candidate decision

Each candidate decision must contain:

- decision: `eligible`, `ineligible`, or `needs_confirmation`
- fact snapshot revision and rule version
- satisfied, failed, and unknown conditions
- evidence references for each non-user fact
- visibility status checked at presentation time
- partial/freshness flags for enrichment

### Tool result

Every model-callable backend tool returns a versioned, strict response containing status, facts, evidence references, freshness, partial flag, stable error code, and correlation identifiers. It does not expose unrestricted raw source payloads.

## Proposed Product Defaults and Decision Gates

These defaults allow non-dependent work to continue but remain **PROPOSED**, not silently approved product behavior:

| Decision | Proposed default | Gate |
|---|---|---|
| Model selection | Administrators manage a qualified allowlist; no normal-user picker initially | Confirm before M02 UI/permission release |
| Default release switch | Affects new tasks only | Confirm before M02 migration behavior |
| Same-task model switch | Apply at next turn boundary; preserve canonical task state | Confirm before M02/M03 |
| Customization | Versioned prompts, examples, knowledge, and bounded policies; fine-tuning later | Confirm before M02/M09 |
| First visible candidates | Location, budget, occupants, and move-in intent known; user may request an earlier bounded preview | Confirm before M08 |
| Geo/route pilot | One area, one destination type, one provider | Confirm before M06/M07 |
| External spend | Use only already-authorized services; otherwise no paid dependency | Confirm before any paid call |

## Acceptance Scenarios

The normative scenario payloads are in [`golden-scenarios.json`](./golden-scenarios.json). Each contains redacted input messages, starting state, expected preference operations, expected server state, candidate decision, required evidence, and prohibited outcomes.

- **SCN-016-001 Budget correction:** a newer explicit maximum replaces the old value at a new revision.
- **SCN-016-002 Shared-rental withdrawal:** an explicit cancellation removes only the relevant condition; model omission cannot remove it.
- **SCN-016-003 Cooking restriction:** an otherwise strong candidate with unknown user tolerance prompts clarification rather than automatic rejection or recommendation.
- **SCN-016-004 Ambiguous date:** relative or underspecified move-in language remains a clarification until its time basis is established.
- **SCN-016-005 Ambiguous address:** multiple geocoding matches do not silently select a destination.
- **SCN-016-006 Zero results:** the system offers explicit relaxation options without applying them.
- **SCN-016-007 Model switch:** a turn-boundary release change preserves task state and does not copy provider-private conversation state.
- **SCN-016-008 Provider failure:** cached evidence may be labeled stale; a route or amenity is never fabricated.
- **SCN-016-009 Stale async result:** a result for an old preference revision cannot replace the current recommendation.
- **SCN-016-010 Untrusted listing content:** source text cannot trigger tools or alter system policy.

## Metrics

- hard-condition violation rate
- ungrounded factual claim rate
- confirmed-preference retention rate
- stale async overwrite rate
- search recall regression on controlled fixtures
- structured protocol success rate by model role/release
- idempotent duplicate-write rate
- tool/provider success, timeout, and bounded retry rates
- search, first-feedback, cached-enrichment, and uncached-enrichment latency distributions
- cost per completed task and external calls per task
- recommendation stability after irrelevant conversation changes

Metric definitions and M00 observations are frozen in [`baseline.md`](https://github.com/SuperSGAgent/Super-SG/blob/cfd069d8dba6f967ba9ba0e2a6a99aff0c9ff5ae/specs/016-rental-assistant-platform-foundation/baseline.md). A target is not reported as achieved until its dataset, concurrency, release, provider, timestamp, and sample count are recorded.

## Delivery Sequence

`M00 -> M01 -> M02 -> M03 -> M04 -> M05 -> M06 -> M07 -> M08 -> M09 -> M10`

A later module may begin only when its direct prerequisites have a completion record. Unrelated work can be prepared, but no module may claim completion based only on compilation, HTTP 200, or prompt output.

## Out of Scope

- Product implementation for M01–M10.
- Autonomous multi-agent decision making.
- A separate vector database, microservice fleet, Redis/Kafka/Celery, or a second application database.
- Self-hosted OpenTripPlanner in the first release.
- Automated landlord contact, negotiation, booking, payment, publication, or administrator approval.
- Paid-provider signup or secret configuration.
- Database reset, silent backfill, or mutation of approved observations.

## Definition of Done for M00

- The architecture and invariants are written and traceable to existing SPECs.
- Recommended defaults are visibly separated from unresolved decisions.
- Golden scenarios are redacted, machine-validated, and cover state, eligibility, evidence, and prohibited outcomes.
- Existing reusable components and gaps are inventoried.
- Live runtime/database/migration observations and historical evaluation limitations are recorded.
- M00 validation passes without invoking a live language model or paid provider and without mutating application data or runtime configuration.
