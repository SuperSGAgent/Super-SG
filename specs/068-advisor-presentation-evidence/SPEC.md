# SPEC-068 — Adviser presentation and evidence consistency

Status: **prepared / not implemented**. Documentation-only preparation after SPEC-067.
Baseline: main `ec2d5d0`, PR #134. Preserve the modular monolith and existing typed
context, tools, canonical reducer, PostgreSQL state, authorization and audit modules.
No new framework, service, vendor or paid dependency is needed for this preparation.

## Evidence and problem boundaries

See ../067-advisor-continuity/random-journey-2026-10-23.md for the five frozen,
first-submit real-web turns. This is now a development regression, not a blind set.

- All five turns completed and displayed the persisted reply; no model/tool rejection.
- Factual interruption did not switch shared-room intent to whole-unit renting.
- Budget1250→1350 and cooking unrestricted→required matched persisted state and
  executed criteria; historical detail continuation succeeded.
- The first sidebar nevertheless displayed cooking both required and unrestricted;
  later it retained duplicate cooking/owner-acceptance rows. The response constraints
  and canonical values were unique. This localizes the observed divergence to the
  presentation path; the exact component cause remains to be reproduced, not assumed.
- First preview card called availability/conditions satisfied or verified, although
  the reply correctly said live availability remained unknown. A historical advertised
  availability date can pass a numeric criterion without being a current confirmation.
- There was no verified route to Woodlands Checkpoint and no confirmed complete match.
- Submit-to-readable-record elapsed seconds:21.331,13.396,15.507,16.663,8.823.
  These include browser submission and polling overhead, not pure model latency.

## Scope and invariants

Only prepare this plan now. During later implementation use an isolated checkout and
complete-data clone; keep3300 unchanged until the final admission gates pass.
Keep the original one-owner/one-task membership trial, default model and ordinary
routing unchanged. Do not rewrite inventory, erase conversation history, expand access,
contact owners, book viewings or change runtime/admission budgets to obtain green results.
No migration is proposed; require a separate reviewed reason if schema work emerges.
Unknown facts never become confirmed because a tool read or normalization succeeded.

## Ordered implementation gates

### 1. Reproduce and unify preference presentation

Trace canonical values → API constraint projection → client state/reconciliation → DOM.
Reproduce reset and successive turns in the same mounted page, not only a fresh render.
Check stable business-field keys rather than shared display kind/label; verify the actual
cause before changing it. Use one canonical constraint projection; do not union stale
rows with the latest response, or solve this with another semantic extractor.

Tests: pure projection; mounted multi-turn UI integration for reset, cancellation and
replacement; canonical API state; desktop and390px live browser, reload and request replay.
Gate: exactly one visible row per active field, no withdrawn facts, labels/strengths
agree with state and query, no stale row after reset, no unrelated task/history change.
Run complete Web suite/lint/build; run backend/full integration gates if projection
or domain contracts change. Finish this gate before stage2.

### 2. Share evidence-aware conclusions across text and cards

Audit existing evidence/read/authority DTOs before extending them. Separate the axis
of criterion comparison (pass/fail/unknown) from authority and freshness (advertised,
normalized, retrieved, independently confirmed). Reading an ad is not verifying its truth.
A source date passing a bound should display an attributed comparison, e.g. advertised
availability date precedes your latest move-in; current vacancy still unconfirmed.
The same evaluator/presenter contract must feed card and adviser context; do not create
an independent card-side business rule engine. Preserve source, observation timestamp,
unknowns, conflicts and any explicit confirmation evidence.

Tests: historical availability; missing/current confirmation; source conflicts;
restricted cooking; expired/stale evidence; no-match/preview versus confirmed match.
Gate: zero text/card contradictory verified claims in the retained development cases;
unknown live availability and normal cooking permission remain unknown where unsupported.
Run appropriate full API, actual PostgreSQL, Web and browser gates before stage3.

### 3. Complete a bounded destination/commute investigation

Reuse existing place, enrichment and route infrastructure; assess its registered API
contracts before adding a thin typed tool adapter. No new geocoder/agent framework.
Resolve destination identity; distinguish an area from a unique property endpoint.
With usable property coordinates and provider credentials, read an actual cached route
or request the existing bounded route workflow; return pending/stale/failed honestly.
Respect tenant/revision fencing, endpoint precision, provider/time semantics and query
budgets. A place fact must not mutate requirements; unknown coordinates are not an area
centroid. Ask only a concrete missing decision. Do not declare near-work or minutes
without route evidence, and do not silently harden a soft travel preference.

Gate: demonstrated search→owned candidate→endpoint/route check→attributed comparison,
or truthful actionable missing-evidence result; no fabricated route, cross-tenant cache
reuse, automatic contact or weakening of hard requirements. Test provider absence,
timeout, pending route, multiple campuses, stale revisions and no valid candidate.

### 4. Instrument and qualify performance without weakening safeguards

Record model request durations, provider wait, tool/database time, bounded review,
workflow duration and separate browser end-to-end measurements. Identify observed
bottlenecks before optimization. Reuse safe caching/context bounds and immutable
release policies; never remove required rejection review or evidence checks for speed.

Freeze same-input old/new controls for causal performance comparisons. Report model
calls/tokens, failures, setup versus scored turns, sample size and latency definitions.
Keep the existing15s production admission rule unchanged and state exactly which metric
it applies to. A failed latency/cost gate blocks default/production promotion even when
functional checks pass; only the existing bounded staged local trial may continue.

### 5. Independent journeys and protected delivery

After fixing development cases, freeze genuinely new complete journeys before any
submission. Include interruption, edit/cancel, historical detail, unknown facts, tool
failure and final comparison. Save every first result before scoring; do not select
successful retries. Once a set informs repair, move it to development and freeze another.
Verify reply/state/query/card consistency, account isolation, exact-ID replay without
new writes, history retention and unchanged comparison-task hashes/inventory.
Run final complete repository gates and exact-head CI, then protected merge and serving
main verification. No rollout or production admission is implied by this prepared SPEC.

## Required per-stage report

- changed/not-changed scope and exact version;
- first failure and demonstrated cause, not a guessed model diagnosis;
- full versus targeted tests, actual database/browser evidence and limitations;
- calls/tokens/time definitions and operational admission results;
- pass/fail for the next gate, residual defects and rollback boundary.

Do not call transport success, five good replies or large test counts general intelligence.
