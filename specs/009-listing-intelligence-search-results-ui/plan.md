# SPEC-009 Plan

Status: BUILDING_READY — complete executable package prepared for Human Contract Freeze.

Implement the listing-intelligence results experience in `apps/web/src` using the existing Next.js App Router, application shell, rental intake, design tokens, and shared UI primitives. Keep mock listing data, evaluation, duplicate grouping, filtering, sorting, demo-state selection, and shortlist state deterministic and local to the browser session.

The DAG is `BUILD-001 -> REVIEW-001`. BUILD-001 resolves to Qwen as the primary frontend provider, with Codex available only through the Framework v0.3.7 bounded fallback rules. REVIEW-001 resolves to Codex as the normal independent reviewer for this R2 candidate. Reviewer fallback is forbidden; if Codex implements through bounded fallback, the executable independence rule must resolve review to Grok.

BUILD-001 may modify only `apps/web/src/**`. It must not modify completed SPEC contracts, Framework files, backend/database code, environment files, or persistent storage. Deterministic listing evaluation should be isolated in testable pure functions where practical and consumed by accessible responsive components.

Validation covers Framework validation and qualification, frontend lint and production build, deterministic state/evaluation behavior, route compatibility, accessibility basics, exact-candidate CI, and independent review. Candidate freeze occurs only after integration; all post-freeze evidence is non-HEAD-mutating.
