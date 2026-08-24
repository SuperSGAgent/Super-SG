# SPEC-009 Product Contract

# Objective

Extend the completed SPEC-008 rental intake into a complete, client-local listing-intelligence results experience that deterministically explains which mock homes are viable, rejected, incomplete, risky, duplicated, filtered, sorted, and shortlisted.

# Scope

- A mock listing-results experience reachable from the existing Rentals workflow.
- Responsive listing cards with price, bedrooms, area, property type, commute, lease, pet, and source facts.
- Deterministic evaluation of hard and soft rental constraints with visible PASS/FAIL explanations.
- Explicit missing-information and risk/warning indicators without claiming live verification.
- Deterministic duplicate grouping across mock source records.
- Client-local filter and sort controls.
- Session-only shortlist interactions.
- A results summary for total, viable, rejected, incomplete, and shortlisted listings.
- Loading, empty, error, no-viable, and populated mock states.
- Reuse of existing shell, tokens, primitives, and SPEC-008 intake concepts.

# Invariants

## INV-001 Scope remains client-only

Implementation changes only approved web UI paths and introduces no backend, database, crawling, live ranking, or persistence.

## INV-002 Existing routes remain compatible

Home, Rentals, Saved, and Settings continue to render within the existing application shell.

## INV-003 Mock listings are explicit

Every displayed listing is labeled or described as mock data and no source freshness or availability claim is made.

## INV-004 Constraint evaluation is deterministic

The same listing and constraint inputs always produce the same hard/soft PASS, FAIL, or missing-information outcomes.

## INV-005 Hard failures reject

Any failed hard constraint places a listing in the rejected category and exposes the failed requirement.

## INV-006 Soft failures remain explainable

Soft constraint failures are visible but do not by themselves reject an otherwise viable listing.

## INV-007 Missing information is distinct

Unknown facts are marked as missing rather than silently treated as PASS or FAIL, and incomplete listings remain identifiable.

## INV-008 Risk and warnings are visible

Mock source, availability, price, or verification concerns are presented as warnings without asserting real CEA verification.

## INV-009 Duplicate grouping is deterministic

Records sharing the bounded mock duplicate key are grouped consistently and expose their source count.

## INV-010 Filters preserve evaluation truth

Filtering changes visibility only and never changes a listing's deterministic evaluation.

## INV-011 Sorting is stable

Supported sort modes have deterministic tie-breaking and do not mutate the underlying mock data.

## INV-012 Shortlist is session-only

Shortlisting updates local UI state and summary counts but is not presented as persistent Saved data.

## INV-013 Summary counts are consistent

Total, viable, rejected, incomplete, and shortlisted counts derive from the same evaluated listing collection shown to the user.

## INV-014 Feedback states are complete

Loading, empty, error, no-viable, and populated states have accessible status messaging and recovery actions where applicable.

## INV-015 Accessibility and responsiveness are preserved

Controls have labels, listing status is programmatically understandable, keyboard interaction works, and the UI avoids horizontal overflow at existing breakpoints.

## INV-016 Excluded decisions remain absent

The experience does not produce a Top-3 final decision brief, live recommendation, booking, negotiation, messaging, or agent action.

# Scenarios

## SCN-001 Open mock results

A user continues from Rentals and sees a populated mock results experience with summary counts.

## SCN-002 Inspect a viable listing

A viable card shows all hard constraints passing and explains soft matches or misses.

## SCN-003 Inspect a rejected listing

A rejected card identifies at least one failed hard constraint.

## SCN-004 Inspect incomplete information

A listing with unknown facts displays missing-information markers and contributes to the incomplete count.

## SCN-005 Review warnings

A listing with mock risk signals displays a clear non-verification warning.

## SCN-006 View duplicate group

Duplicate mock records appear as one group with the number or names of represented sources.

## SCN-007 Filter results

A user filters by evaluation status or property facts and the visible set updates without changing summary truth.

## SCN-008 Sort results

A user sorts by recommended order, price, or commute and receives stable deterministic ordering.

## SCN-009 Add to shortlist

A user shortlists a listing and the session-only shortlist state and count update.

## SCN-010 Remove from shortlist

A user removes a shortlisted listing and the count updates without writing Saved persistence.

## SCN-011 No viable state

Selecting the no-viable demo state shows rejected/incomplete explanations and an action to adjust requirements.

## SCN-012 Loading, empty, and error states

Each bounded demo state is selectable or reachable, announced accessibly, and recoverable without a network request.

## SCN-013 Responsive keyboard use

Filters, sorting, details, and shortlist controls remain keyboard-operable at narrow and wide viewport widths.

## SCN-014 Preserve intake boundary

The results experience reuses the rental requirement summary without altering the frozen SPEC-008 contract or claiming backend integration.

# Out of Scope

- Real portal crawling or live listing ingestion.
- Backend search API or server-side listing intelligence.
- Live LLM ranking or recommendation.
- Persistent Saved storage.
- Messaging, booking, viewing, negotiation, or agent communication.
- Real CEA identity, registration, or compliance verification.
- Top-3 final decision brief.
- SPEC-010 or unrelated product functionality.
