# SPEC-011 Plan

Status: BUILDING_READY — Human Contract Freeze required before provider dispatch.

## BUILD-001 — backend persistence and API

Implement the authenticated shortlist model, ownership-safe add/remove/list endpoints, normalized saved-listing response, missing/inactive handling, and backend tests. Primary role: backend; risk R2.

## BUILD-002 — frontend Results and Saved integration

Replace formal session-only shortlist behavior with authenticated API actions, add real Saved loading/error/empty/unauthorized states, and preserve existing Results UI structure. Primary role: frontend; risk R2.

## QA-001 — integration and authorization coverage

Exercise Results → API → persistence → Saved refresh, idempotency, ownership isolation, missing/inactive states, and failure behavior. Primary role: data; risk R2. Depends on BUILD-001 and BUILD-002.

## REVIEW-001 — independent final verification

Review exact candidate against all frozen invariants/scenarios and evidence. Primary role: reviewer; risk R2; no implementation fallback.

The implementation is a bounded vertical slice. No provider task may modify SPEC-001 through SPEC-010 or Framework files. The final candidate must be validated on a supported PostgreSQL environment, frontend lint/typecheck/build, Framework validation/tests, and exact-candidate CI before review.
