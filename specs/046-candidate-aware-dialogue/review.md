# M2 delivery evidence

## Implementation

- Candidate facet/criterion-status aggregates (50-row page), versioned deterministic question scoring, true ambiguity first, bounded semantic question history in canonical task JSON.
- Existing task owner/revision/idempotency machinery retained; PostgreSQL API regressions assert persisted signatures and replay without model/search duplication.
- Optional-room questions require both user relevance and known candidate differences. Missing listing evidence is not a reason to repeat answered requirements.
- Server owns all candidate selection. Total three displayed cards, aggregate-only advisor model context, no raw listing descriptions, IDs, addresses, titles or individual rents.
- Purpose-specific destination anchors no longer hard-filter residential zones. Closed NUS/NTU school-only model area mistakes normalize to canonical destination. Coarse hints never prove commute.
- New v5 snapshots remain distinguishable from historical v1 snapshots without mutating or rerunning history.
- Explicit cooking optionality cancels legacy qualitative alias; permission alone retains qualitative constraints. Room literal fallback retains bathroom optionality and landlord acceptance independently.
- Degraded extraction cannot show fresh recommendation/alternative cards using potentially stale hard intent.

## Gates

- Full backend suites: 913 passed (906 general + 7 contacts), no skips. Includes explicit ambiguity dominance and persisted question-signature/replay regressions.
- Web 138 passed, ESLint and Next 16.4.2 production build passed.
- Framework validation/test/qualification and SPEC-001 dry run passed; qualification 42 passed.
- Production Web audit zero findings; no dependency changes in this milestone. Existing dev-only audit debt is not represented as solved.

## Real UAT (not a mocked extraction)

Existing configured Qwen/Dashscope endpoint and existing local test account, isolated API 8500/Web 3500/database phase_ab_m2_uat. Reused local Auth/Storage configuration; original business checkout/services/database not changed. No new provider/key or budget change.

Two real API turns: complete NUS/private-room/budget/one-person request, then no resident landlord plus optional private bathroom. Both final calls extraction_status=model, HTTP200 (~11.33s and4.47s); exact request replay differs only by replayed=true and makes no second model call. Initial UAT discovered school-as-area duplication; final test proves it absent. Missing rental-period/privacy evidence honestly produces no formal recommendation rather than invented match/route.

Chrome: UI sign-in, Task history -> Resume restores canonical conversation and facts. Actual send “预算改成最多1600，其他不变。” makes rental-chat HTTP200; task revision3 contains hard budget1600 and preserves NUS, single occupancy, private room, no landlord, optional bathroom. Current recommendation GET and task updates HTTP200. No new page errors/console errors against fresh baseline. 390px viewport document width390; desktop1440 screenshots inspected. Mobile screenshot private artifact 32361c0d-1170-47d4-9f97-b125c323b7f5.jpg. No message to an agent/landlord and no route provider invoked.

## Honest remaining scope

M3 owns weighted scoring/explanation/snapshot expansion and complete Phase-A/performance qualification. This planner bounds its facet input to50; existing search still evaluates its database candidate pool before paging. M4–M6 geo/POI/routes/async fences and final integration not completed here. Original service8000 readiness remains on its old checkout; this is NOT a business cutover.

Protected PR, CI, merge SHA and formal-main wire verification are pending at commit time and must be verified before calling M2 delivered.
