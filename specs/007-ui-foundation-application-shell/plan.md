# SPEC-007 Plan — UI Foundation & Application Shell

Status: PLANNING — complete package prepared; Human Contract Review and Product Owner approval required. No BUILD has started.

## Delivery boundary

Implement the web shell in `apps/web/src` using the existing Next.js App Router and installed React/Tailwind/shadcn-compatible primitives. The result is a navigable, responsive visual foundation with mock-only page skeletons. It has no business state, backend calls, or persistence.

## Existing architecture and reuse

- Reuse `apps/web/src/app/layout.tsx`, `globals.css`, the existing `@/components/ui` convention, `cn` utility, Next.js App Router, and installed icon/component dependencies.
- Keep the root layout responsible for document metadata and global styling; keep shell composition in web components and route segments.
- Use local mock data only for deterministic empty/preview states. Do not introduce a client data-fetching layer.

## Proposed executable DAG

1. `BUILD-001` — implement the responsive shell, routes/page skeletons, design tokens, shared primitives, and loading/empty/error states within `apps/web/src/**`; add focused UI tests or deterministic validation where the current stack supports them.
2. `REVIEW-001` — independently review the exact candidate for shell scope, accessibility, responsive behavior, backend-contract isolation, and visual consistency under the normal R2/Qwen review route.
3. Blocking review findings may trigger bounded web-only repair, deterministic validation, a new exact candidate, and independent re-review. No business feature expansion is allowed.

## Validation commands

```bash
npm run framework:validate
npm run framework:test
npm run framework:qualify
cd apps/web && npm run lint && npm run build
cd apps/api && uv run ruff check src tests && uv run pytest
```

The candidate must also pass repository GitHub CI for framework, backend, frontend, and security before Human Review.

## Risk

Implementation risk is R2: the change is UI-only and read-only with no backend contract or external side effect. Independent review is R2 and therefore uses Qwen; Grok is escalation-only if a concrete architecture, security, or external-side-effect risk appears.

## Human decisions requested

- Confirm the initial route labels/ordering: Home, Rentals, Saved, Settings.
- Confirm that the Rentals/Saved pages should remain skeleton/empty states until later SPECs.
- Confirm the default visual direction may remain the existing neutral token palette while the product brand is refined later.
