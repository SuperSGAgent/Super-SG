# SPEC-008 Product Contract

# Objective

Extend the SPEC-007 UI foundation with a complete mock-only rental-intake flow that converts natural-language and structured inputs into editable hard/soft constraints and presents a bounded Search/Continue outcome.

# Scope

- Formal Rentals-page intake experience with responsive, accessible UI.
- Natural-language requirement input and editable structured constraint chips/summary.
- Structured fields for budget, bedrooms, location, commute target/max time, move-in date, lease duration, property type, and pet requirement.
- Add, edit, remove, clear, hard/soft classification, validation, loading, empty, error, and mock Search/Continue states.
- Client-local mock state only; no persistence, backend calls, search engine, ranking, or listing intelligence.

# Scope

# Invariants

## INV-001 Scope remains UI-only

Implementation changes only the approved web UI paths and does not modify backend, database, auth, or existing DONE SPEC contracts.

## INV-002 Rentals route is the intake entry point

The existing Rentals route renders the rental-intake experience without changing Home, Saved, or Settings route contracts.

## INV-003 Natural-language input is available

The user can enter a free-form rental requirement in an accessible labeled control.

## INV-004 Structured constraints are represented

Budget, bedrooms, location/area, commute target/max time, move-in date, lease duration, property type, and pet requirement have explicit editable representations.

## INV-005 Hard and soft semantics are visible

Each active constraint exposes whether it is hard or soft and the user can change that classification.

## INV-006 Natural-language conversion is mock and deterministic

The mock parser derives a visible constraint summary from supported example terms without claiming real search or AI completeness.

## INV-007 Constraint chips are editable

Users can add, edit, remove, and clear constraints without a page reload.

## INV-008 Search/Continue is bounded

The primary CTA validates the current intake and produces only a mock loading, empty, or error result state.

## INV-009 Validation is actionable

Invalid or incomplete required input is announced near the relevant control and prevents a misleading success state.

## INV-010 State feedback is complete

Loading, empty, and error states have accessible labels and stable layout behavior.

## INV-011 Responsive behavior is preserved

The intake remains usable across the existing responsive shell breakpoints without horizontal overflow.

## INV-012 Accessibility basics are preserved

Controls have labels, keyboard-operable actions, sensible focus order, and programmatically understandable status updates.

## INV-013 Scope exclusions remain absent

No real listing fetch, recommendation/ranking, saved persistence, booking, viewing, messaging, or agent communication is introduced.

## INV-014 Existing foundation remains compatible

Shared tokens and primitives are reused where applicable and existing framework/frontend validation continues to pass.

# Scenarios

## SCN-001 Open Rentals

Opening `/rentals` shows the rental-intake form with a clear primary CTA.

## SCN-002 Enter natural language

A user enters “预算 3500，新加坡 CBD 30 分钟内，2 bedroom，可以养猫” and receives a visible editable mock constraint summary.

## SCN-003 Add structured constraint

A user adds a structured budget, bedroom, area, commute, date, lease, property, or pet constraint.

## SCN-004 Edit constraint

A user changes a constraint value and sees the chip/summary update immediately.

## SCN-005 Toggle hard/soft

A user changes a constraint from hard to soft or soft to hard and the visible classification updates.

## SCN-006 Remove constraint

A user removes one active constraint and only that constraint disappears.

## SCN-007 Clear constraints

A user clears all active constraints and sees the intentional empty state.

## SCN-008 Validate incomplete intake

Submitting an incomplete or invalid intake shows actionable validation and does not enter success.

## SCN-009 Continue with valid mock intake

Submitting a valid intake shows loading and then a deterministic mock empty/result state without a network request.

## SCN-010 Recover from mock error

The mock error state presents an accessible retry/reset action that returns the user to an editable intake.

## SCN-011 Responsive and keyboard use

The primary intake path is usable by keyboard at narrow and wide viewport widths.

## SCN-012 Preserve existing routes

Navigating between Rentals and Home/Saved/Settings preserves the existing shell navigation and route behavior.

# Out of Scope

- Real PropertyGuru, Carousell, or other listing scraping.
- Backend search API, recommendation/ranking engine, listing intelligence, saved persistence.
- Booking, viewing, messaging, or agent communication.
- SPEC-009 or any unrelated product feature.
