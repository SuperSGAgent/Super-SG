# SPEC-044 — Phase A/B Architecture Freeze (Milestone 0)

Status: AUTHORIZED 2026-10-19. Implementation and delivery checks in progress.
Authority: user requested strict execution of `Super-SG-Phase-A-B-Action-Guide.md`
and confirmed “六项全部采用，开始执行”. This supersedes the experimental
SPEC-040/042 unconditional confirmation and alternative-consent behavior only
where the newly accepted guide differs; it does not authorize hard relaxation.

## Objective

Freeze the advisor contracts, selective migration map and measurable baseline
before implementing Milestones 1–6. Baseline is origin/main `696a135` (SPEC-038),
not the working business checkout `ecc6a41` or experimental `37e6136`.
Existing solutions preflight: retain existing Pydantic, PostgreSQL transactions,
Alembic, PostGIS, outbox and controlled workers. No new agent framework, queue,
microservice, paid integration or model-provider change is needed for M0.

## Scope

- Authoritative contract and closed enums, revision/ownership and evidence rules.
- Retain/refactor/discard map for SPEC-039–043; no experimental branch merge.
- Golden conversation manifest, current behavior baseline and later acceptance.
- Single active Alembic graph; archive duplicate historical branch unchanged.
- Derive readiness expectation from the deployed release's actual migration head.
- Python and Node production dependency audit in CI.

## Invariants

### INV-001 — Facts and authority

PostgreSQL owns preference state and accepted turns. LLM proposals pass field-level
validation; raw listing prose is untrusted. Missing evidence is never false or a
verified positive. Task state and explicitly enabled long-term profile are separate.
See `contract.md` for field, action, event and version definitions.

### INV-002 — Accepted product defaults

Full sufficient briefs may receive summary plus recommendation in one turn.
Importance is primary/important/nice_to_have. Initial retrieval/route/display limits
are 50/10/3. Unknown departure time needs clarification or explicit acceptance of a
disclosed representative time. A short route budget yields pending evidence then
revision-fenced asynchronous refresh. Labelled soft alternatives need no redundant
consent; changing any hard constraint always requires explicit user agreement.

### INV-003 — Selection boundary

Known hard failures are excluded before ranking. Unknown decisive evidence enters
needs-verification, never verified-fit. A hard-unknown candidate may appear only in
a separately labelled preliminary group; it cannot acquire “satisfied” status.
Refresh/replay reads stored snapshots; neither invokes models nor providers.

### INV-004 — Migration integrity

Only the active acquisition lineage is deployable. Archived duplicate media DDL is
not merged or applied. Existing legacy-stamped databases fail readiness until a
separately reviewed bridge. No stamp-to-head or destructive reset. M0 has no new
schema revision; validate the existing active chain on disposable PostgreSQL in
public and extensions layouts and an upgrade/downgrade/upgrade boundary at 0036.

### INV-005 — Honest delivery

M0 is not Phase A/B completion. Each following milestone requires a separate SPEC,
PR and evidence. No WhatsApp/WeChat/contact/negotiation/booking/payment. No live
route claim without a real authorized provider result. Protect retained acceptance
ports and data. No baseline failures may be silently relabelled as passed.

## Scenarios

### SCN-001 — Readiness

Liveness stays available while DB revision mismatch returns readiness 503. Matching
deployed head returns 200. Unavailable DB returns 503 without leaking connection
credentials. A deployed release must have exactly one active migration head.

### SCN-002 — Historical branch

Fresh migration discovery reports only 0036. Four legacy files remain unchanged,
but never participate in active upgrade. Business database remains untouched until
tested formal-main deployment; no automatic legacy bridge is introduced.

### SCN-003 — Golden baseline

The manifest maps every conversation case to its stage, expected action, preserved
facts and forbidden behavior. Baseline records what is implemented/missing at
SPEC-038, not fabricated LLM quality scores. M1–M6 turn these cases into executable
unit/PostgreSQL/live browser evidence; manifest presence alone cannot pass them.

### SCN-004 — Release gates

Full backend, Ruff, Web regression/lint/build, framework/qualification and security
checks reach success before protected landing. Browser/real DB/service evidence
is recorded separately; a queued job or missing provider stays incomplete.

## Out of Scope

Implementing M1–M6 inside this PR, arbitrary profile inference, new live provider
calls, history backfill, destructive DB work, external messaging workers, new
infrastructure, or changing the assistant/model subscription settings.
