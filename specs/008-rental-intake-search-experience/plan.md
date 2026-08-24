# SPEC-008 Plan

Status: BUILDING_READY — complete executable package prepared for Human Contract Freeze.

Implement the Rentals intake experience in `apps/web/src` using the existing Next.js App Router, shell, design tokens, and shared primitives. Keep all state local and deterministic. The parser is a bounded mock conversion for the supported example vocabulary; it must never imply a real search service.

The DAG is `BUILD-001 -> REVIEW-001`. BUILD-001 is a Qwen-primary frontend task under Framework V0.3.1 routing, with Codex as the bounded implementation fallback if Qwen preflight is unavailable. REVIEW-001 is an independent Codex review for this R2 candidate; Grok is escalation-only.

Validation covers framework qualification, frontend lint/build, route/state behavior, accessibility labels, and exact-candidate CI. No backend or database work is permitted.
