# SPEC054 local acceptance

## Implemented

- Explicit same-task, exact-current-candidate rejection; optional reason, later explanation and undo. No fact qualification, global listing status, preference value/turn revision or account memory is inferred from feedback.
- Independent feedback context in typed consultation JSON; monotonic revision, max200 current exclusions, append-only private events with actor/source/nonce/hash. Source snapshot membership/owner/freshness, expected preference/feedback revisions, replay and competing tabs are guarded.
- Rejected IDs are excluded in SQL before inventory counts and candidate pools, not just hidden from visible3. Internal task search and Top10 route pools share this server-owned context. Generic browse remains unchanged.
- Snapshot JSON binding/current lookup and worker pre/post-I/O fences bind feedback context. Route-only metadata is stripped before the existing strict commute request. Feedback context is recorded in workflow events for replay; facts remain distinct.
- Client-writable task cache cannot restore a rejected recommendation, even by forging a matching feedback revision. After feedback, hydration requires the authoritative current snapshot endpoint. Failed server verification hides cached recommendation evidence.
- UI confirms exact scope, accepts blank reasons, supports task feedback/undo and explicit re-match. No automatic model/provider call on a feedback action. Vague natural-language "this one" is not automatically resolved to an arbitrary listing; free-conversation feedback extraction and preference-confirmation UX are not claimed in this batch.
- Migration0043 adds private events with RLS and revoked browser roles. Downgrade refuses populated events OR typed task/turn/snapshot JSON, including zero/default feedback versions that old strict models cannot parse. It does not silently mutate historical facts to permit rollback.

## Local gates

- Complete backend1065:1058 general +7 protected-contact tests. Twelve new real-PG tests cover isolation/counts/pool replacement, exact replay/nonce drift/undo, reasons without inference, stale/expired snapshots, queued and in-flight route feedback, forged UI cache, competing tabs, routed auth/privacy, downgrade of default JSON, and the normal rental-chat re-match path with an explicitly synthetic model stub.
- The normal chat API test proves accepted-turn revision advances normally while feedback stays at1, the search tool sees10 remaining internal candidates, its workflow event records the exact feedback/exclusion context, and the bound snapshot cannot return the rejected listing. No live model capability is inferred from this stub.
- Initial full33 failures exposed the new feedback field leaking into the older strict commute DTO and old test doubles lacking new optional arguments/state; fixed with closed projection/compatible readers and explicit updated mocks, then complete suite rerun. An added rollback test initially used a literal JSON colon as a SQLAlchemy bind and failed; converted to structured bind parameters and reran the complete suite. No isolated pass was substituted for full-suite acceptance; no skips/guards weakened.
- Web152, Ruff, ESLint, production build, framework validation89/qualification42/dry run passed. No provider library/request implementation or dependency change.

## Real HTTP / Chrome / PostgreSQL

Independent4000/9000, phase_ab_foundation_uat0043, independent fixture signing key/issuer/audience, no Workers/Providers enabled. Four explicitly synthetic listings and a synthetic signed tenant session; not a real login or real renter outcome.

Real clicks: reject candidate1 with no reason -> stale cards disappear -> reload retains rejection/current endpoint204 -> explain via optional reason -> feedback2. PG proves five original preference values/revision1/turn0 and memory revision3/empty entries unchanged. Controlled server-side real search/ranking/snapshot rebuild (no model call, limited to labelled fixture IDs) gives candidates2/3/4 from pool3. Undo via Chrome -> feedback3 -> controlled rebuild restores1/2/3 from pool4. This is not a claim that the UI's model-calling re-match button executed a live model; its normal API path is covered separately by actual PG with a model stub.

Actual HTTP signed owner200/anonymous401/other-owner404, stale context409. Replaying the first reject after later undo returns current feedback3/replayed=true without removing the undo. All browser feedback POST200, task/current GET200/204. API/Web readiness, both localhost/127 CORS and exact process checkout verified. Desktop/mobile390 inspected, document width390. Screens d7d0af60-183b-46d9-8fc4-661b9510f270.jpg /94394969-ff96-4b9c-b096-277688b1762f.jpg. Pageerrors[]; no new console errors (one retained historical expected SPEC052409 at06:56Z).

## Delivery boundary

Final-head four-check CI, guarded merge and formal-main0043 runtime verification remain pending at this local record. Original business0035/3000/8000 unchanged. SPEC052 strategy/closed-control fast path/terminal quality grader and SPEC051 facilities remain outstanding; do not call the full agent intelligence foundation complete.
