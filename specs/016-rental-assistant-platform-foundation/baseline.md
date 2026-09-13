# M00 Baseline — 2026-09-13

## Method and Safety

This baseline was collected read-only from the current checkout, launch-agent processes, local UAT database, repository tests, and stored reports. It did not reset data, change configuration, run a migration, or invoke a live model, geocoder, POI, or routing provider.

## Runtime Snapshot

| Item | Observation |
|---|---|
| Git base | `main` at `ed83efd` before the M00 branch |
| Working branch | `feat/rental-assistant-foundation-m00` |
| API | FastAPI/Uvicorn from this checkout on `127.0.0.1:8000` |
| Web | Next.js 16.3.2 from this checkout on `127.0.0.1:3000` |
| Worker | acquisition worker from this checkout |
| Launch agents | `com.rookie.super-sg-api`, `com.rookie.super-sg-web`, `com.rookie.super-sg-worker` |
| UAT database | `spec014_review_uat` |
| UAT Alembic version | `20260913_0019` |
| Repository Alembic heads | `20260903_0008`, `20260913_0019` |
| Default `.env` database current | `20260903_0008` |

The split Alembic heads and different local database currents are a mandatory preflight concern. Later modules must target a named database explicitly and must not run a broad `alembic upgrade head` by assumption.

### Read-only UAT counts

| Entity | Count |
|---|---:|
| Listings | 242 |
| Published listings | 242 |
| User tasks | 4 |
| Acquisition sources | 1 |
| Database LLM profiles | 0 |
| Active database LLM profiles | 0 |

The absence of a database model profile while chat has historically operated confirms that configuration can fall back outside the governed database path. M02 must make the effective release explicit rather than assuming the Admin table is the sole runtime authority.

### Health sampling

Ten sequential local `/health` requests produced a 1.00 ms minimum, 1.16 ms median, and 32.74 ms maximum sample. This is only a process-health baseline, not a search or conversation latency claim. It has no concurrency load and must not be compared to the M05 P95 target.

## Reusable Components

| Capability | Existing implementation | Reuse direction |
|---|---|---|
| Core listing identity/history | SQLAlchemy models and append-oriented observations | Preserve SPEC-001 authority |
| Deterministic screening | `services/screening.py` and screening API | Extend typed reasons; do not move to LLM |
| Search | `services/search.py` and authenticated route | Push hard filters before limits in M05 |
| Task persistence | `UserTaskService`, owner checks, JSON state, revision conflict | Reuse identity/history seam in M03 |
| Model configuration | `LLMProviderConfig`, Admin routes/UI | Evolve to immutable releases in M02 |
| Rental chat | `routes/rental_chat.py` | Extract prompt/provider/business logic in M02/M03 |
| Shortlist | SPEC-011 routes/service | Keep owner-scoped persistence |
| Acquisition evidence | adapter, immutable revisions, Review, media | Preserve provenance; fix source-boundary pollution in M01 |
| Durable work claiming | PostgreSQL job claim, lease, heartbeat, `SKIP LOCKED` | Audit/generalize rather than clone for M04/M07 |
| CI | backend, frontend, framework, security jobs | Keep all four required gates |
| Evaluation seed | `scripts/evaluate_rental_agent.py` and stored report | Convert to versioned/offline fixtures before asserting current quality |

## Confirmed Gaps

1. `rental_chat.py` contains provider invocation, prompt, schema assumptions, and state-repair logic in the route boundary.
2. The runtime assumes `/chat/completions` plus `json_object`, which is not a provider-neutral business contract.
3. The model emits a full constraint list each turn; omission can be mistaken for deletion and the frontend transports the purported authoritative snapshot.
4. A single global active-model concept has no immutable per-turn release or recorded capability qualification.
5. Search applies a bound to the initial SQL set before every later eligibility concern has been resolved, creating a recall risk.
6. Async user enrichment has no shared turn/revision/release result contract yet.
7. The observed database has no model profile rows, so the effective runtime model is not fully governed through the existing Admin persistence path.
8. Source parser evidence can include content outside the current listing card; M01 must fix the boundary before enrichment trusts those facts.

## Historical Evaluation Limitation

`apps/api/reports/rental-agent-eval-latest.json` was generated on 2026-09-03 for suite `rental-agent-realistic-v2`. It records an average score of 99.1 and 7 of 8 scenarios passing; `nus_student_shared` failed `hard-criteria-evidenced`.

This report is retained as historical evidence only. It does not record the effective provider/model release or listing snapshot and therefore cannot be reproduced as a current M00 quality result. The live evaluator can call a configured model and may incur provider usage, so M00 deliberately did not rerun it. M02/M10 must add release, protocol, fact-snapshot, timestamp, sample count, and cost metadata before a model score is used for a release gate.

## Metric Definitions

| Metric | Numerator / denominator | M00 gate |
|---|---|---|
| Hard-condition violation rate | displayed recommended candidates that explicitly violate a confirmed hard condition / all displayed recommended candidates | target 0; not yet measured on a versioned run |
| Ungrounded factual claim rate | factual recommendation claims without a valid evidence reference / all factual recommendation claims | target 0; not yet measured |
| Confirmed-preference retention | confirmed conditions preserved after a turn or model switch unless explicitly superseded/removed / confirmed conditions entering those operations | target 100%; golden contract established |
| Stale overwrite rate | stale async results that replace current state / stale async results delivered | target 0; golden contract established |
| Search recall regression | expected eligible fixtures not returned / expected eligible fixtures | target 0 on controlled fixtures; dataset to be implemented in M05 |
| Structured protocol success | valid role-specific responses accepted without repair / provider attempts | recorded per provider, model, role, release, and schema; threshold set in M02 |
| Idempotent duplicate-write rate | duplicate consequential writes after retry / retried consequential commands | target 0 |
| Provider success/timeout | completed or timed-out calls / all calls | recorded by provider, operation, timeout, and retry count |
| Search latency | API service duration from validated query to candidate decision response | report p50/p95/p99 with dataset size and concurrency |
| First feedback latency | accepted user message to first durable progress event | report p50/p95/p99 by release |
| Enrichment latency | task accepted to usable result, separated into cache hit/miss | report by provider and freshness |
| Cost per completed task | attributed model plus external-provider cost / completed user tasks | report currency, pricing snapshot, and release |
| Recommendation stability | top candidate set unchanged after irrelevant conversational changes / irrelevant-change trials | threshold set after M08 fixtures |

## M00 Acceptance Evidence

- Ten synthetic scenarios cover preference replacement/removal, restriction clarification, date/address ambiguity, zero results, model switching, provider failure, stale async results, and untrusted source text.
- Each scenario contains an input, starting state, expected patch, expected state, expected eligibility decision, required evidence, and prohibited outcomes.
- The fixture contains synthetic identifiers only and is validated offline by `test_rental_assistant_foundation_contract.py`.
- Exact assistant prose is intentionally not part of pass/fail behavior.

## Next Gate

M01 may start after this baseline is merged. M02 behavior that exposes model switching remains blocked on the proposed product defaults in SPEC-016 unless the Product Owner explicitly confirms or changes them.
