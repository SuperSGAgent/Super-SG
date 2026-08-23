# SPEC-007 Product Contract — UI Foundation & Application Shell

## Objective

Provide the reusable web foundation for Super Agent: an application shell, navigation, responsive layout, design tokens, common UI primitives, and predictable loading/empty/error states. This SPEC makes the existing Next.js app usable as a product surface without adding rental business logic or changing backend contracts.

## Scope

- Replace the starter page with a responsive application shell containing Header, Sidebar, primary navigation, and a main content region.
- Establish basic client-side routing/page skeletons for Home, Rentals, Saved, and Settings without implementing their business workflows.
- Define reusable typography, color, spacing, radius, elevation, focus, and responsive design tokens using the existing CSS/Tailwind setup.
- Provide reusable Button, Input, Card, Badge, Modal, and state-display components with keyboard and focus behavior appropriate to their role.
- Provide loading, empty, and error presentation states with accessible labels and recovery affordances.
- Support deterministic mock data for shell previews and page skeleton content only.
- Preserve the existing backend and API contracts; no network or persistence behavior is required.

## Invariants

### INV-001 — Existing stack is reused
Implementation remains within the existing Next.js/React/TypeScript/Tailwind/shadcn-compatible web stack; no replacement framework or parallel design system is introduced.

### INV-002 — Shell boundary only
The implementation contains application chrome, navigation, layout, primitives, and page skeletons; it does not implement rental search, requirement elicitation, listing ranking, or other business behavior.

### INV-003 — Backend contracts are unchanged
No backend source, API route, schema, migration, authentication, or persistence contract is modified.

### INV-004 — Navigation is deterministic
Each primary navigation item maps to one stable route and active state; unknown routes render the existing framework fallback behavior.

### INV-005 — Responsive layout
The shell remains usable at narrow, medium, and wide viewport widths without horizontal overflow caused by the shell itself.

### INV-006 — Keyboard accessibility
Interactive shell and common components are reachable by keyboard, expose visible focus, and use semantic controls or equivalent accessible roles.

### INV-007 — Component variants are explicit
Button, Badge, and state components expose bounded variants rather than requiring ad hoc duplicated styles for each page skeleton.

### INV-008 — Input semantics are preserved
Input and Modal primitives preserve labels, focus behavior, disabled/error states, and do not silently discard user-entered values.

### INV-009 — State displays are bounded
Loading, empty, and error states are explicit visual states with concise text; error presentation does not expose secrets, stack traces, or raw backend payloads.

### INV-010 — Mock data is isolated
Mock content is local to the UI foundation/demo surface and is not persisted, sent to the backend, or presented as real rental inventory.

### INV-011 — No premature business logic
The page skeletons contain placeholders and intentional empty states rather than fake search, recommendation, booking, or messaging behavior.

### INV-012 — Design tokens are centralized
Shared visual values are defined through the existing token/theme layer and reused by common components; arbitrary per-page global values are not introduced.

### INV-013 — No regression to existing checks
The web lint/build and required repository CI checks must pass without weakening or removing existing checks.

### INV-014 — Scope is reviewable
All tracked changes remain within the approved web UI scope and explicitly listed files; unrelated application or completed SPEC code is untouched.

## Scenarios

### SCN-001 — Desktop shell
At a wide viewport, the user sees a persistent header, sidebar navigation, active route, and readable main content region.

### SCN-002 — Narrow shell
At a mobile-width viewport, navigation and content remain usable without horizontal overflow; the sidebar collapses or becomes an accessible compact control.

### SCN-003 — Route navigation
Selecting Home, Rentals, Saved, or Settings updates the URL and active navigation treatment while rendering the corresponding skeleton.

### SCN-004 — Shared primitives
The page skeleton can render Button, Input, Card, Badge, and Modal variants from shared components without one-off duplicated implementations.

### SCN-005 — Loading state
A skeleton page can show a loading state with a programmatically understandable label and no layout-breaking flash.

### SCN-006 — Empty state
A page with no mock items shows a clear empty message and a bounded next action or explanation.

### SCN-007 — Error state
A simulated failure shows a user-safe error message and a retry/recovery affordance without exposing implementation details.

### SCN-008 — Keyboard and focus
Keyboard navigation reaches the menu, links, buttons, inputs, and modal close action with visible focus and sensible order.

### SCN-009 — Mock boundary
Mock rental cards or counts are visibly demo content and no request is made to the backend when the shell is loaded.

### SCN-010 — Existing backend remains stable
Backend tests and contracts remain unchanged and pass after the web foundation is implemented.

### SCN-011 — Direct route load
Loading a supported route directly renders its skeleton or stable fallback without requiring a prior navigation click.

### SCN-012 — Visual token consistency
Changing a shared token updates the intended shell/component family without requiring edits across every page skeleton.

## Out of Scope

- Conversational requirement elicitation or changes to SPEC-006 RequirementState/SearchIntent.
- Listing search, filtering, ranking, recommendation, property detail, saved-search persistence, or rental business workflows.
- API routes, backend changes, database migrations, authentication, authorization, or persistence.
- Real network calls, listing ingestion, crawling, external communication, payments, scheduling, or analytics.
- Production design research, brand redesign, animation system, or a replacement component library.
- SPEC-008 or later feature functionality.
