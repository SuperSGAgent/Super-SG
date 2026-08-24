# SPEC-011 Product Contract

# Objective

Upgrade the current session-only shortlist into an authenticated, backend-persisted Saved flow. The backend is the persistence and authorization truth source; Results and Saved consume the same authenticated shortlist contract.

# Scope

- Add a persisted shortlist data model owned by the authenticated user.
- Add authenticated add, remove, and list shortlist APIs.
- Wire the Results shortlist control to the backend APIs.
- Make Saved load the authenticated user's real saved listings.
- Preserve shortlist state across refresh and revisit.
- Represent missing or inactive saved listings honestly.
- Provide real loading, error, empty, and unauthorized states.
- Add backend/frontend integration and authorization tests.
- Retain existing listing search and Results behavior from SPEC-010 without redesigning it.

# Invariants

## INV-001 Authenticated ownership

Every shortlist read/write is authenticated and scoped to the current user; one user cannot read or mutate another user's shortlist.

## INV-002 Backend persistence truth

The backend shortlist store is authoritative. sessionStorage may only support transient UI coordination and must not be the formal shortlist source.

## INV-003 Idempotent add

Adding the same listing for the same user is idempotent and does not create duplicate saved records.

## INV-004 Idempotent remove

Removing a listing for the same user is idempotent and does not fail merely because it is already absent.

## INV-005 Listing ownership boundary

Shortlist mutations accept only listing identifiers that are valid in the supported listing domain and never permit arbitrary user-controlled listing payloads to become persisted records.

## INV-006 Missing and inactive truth

Saved records whose listing is missing or inactive remain explicitly represented with their state; the API and Saved UI never silently present them as active available listings.

## INV-007 Results synchronization

Results shortlist state reflects successful backend add/remove responses and does not claim persistence when the request fails.

## INV-008 Saved refresh persistence

Refreshing or revisiting Saved reloads the authenticated user's shortlist from the backend and reconstructs the same saved state.

## INV-009 Honest UI states

Loading, unauthorized, backend error, and empty states are driven by real API state; no manual demo selector controls the authenticated Saved path.

## INV-010 Stable response contract

Shortlist endpoints return normalized listing identity and explicit saved/listing status fields sufficient for Results and Saved to render consistently.

## INV-011 Authorization failure safety

Unauthorized or forbidden requests do not mutate persistence and return the framework's bounded auth error contract.

## INV-012 Existing feature compatibility

SPEC-001 through SPEC-010 behavior and frozen evidence remain unchanged; no SPEC-010 candidate or Framework artifact is modified.

## INV-013 Scope containment

The implementation does not add booking, messaging, negotiation, external portal sync, LLM ranking, or Top-3 decision brief behavior.

# Scenarios

## SCN-001 Add from Results

An authenticated user clicks save on a returned listing, receives a successful backend response, and sees the listing marked saved.

## SCN-002 Remove from Results

An authenticated user unsaves a listing, receives a successful backend response, and the Results saved state clears.

## SCN-003 Duplicate add

Repeated save actions for one user/listing produce one persisted record and a stable saved state.

## SCN-004 Saved revisit

After saving a listing, the user refreshes or revisits Saved and the backend-loaded listing remains present.

## SCN-005 Empty Saved

An authenticated user with no saved records sees the real empty state and no mock cards.

## SCN-006 Missing listing

A saved record whose listing cannot be resolved is returned and rendered as missing rather than fabricated or silently dropped.

## SCN-007 Inactive listing

A saved record whose listing is inactive is returned with explicit inactive status and an honest Saved presentation.

## SCN-008 Unauthorized read

An unauthenticated Saved request receives the bounded unauthorized state and does not expose another user's records.

## SCN-009 Unauthorized mutation

An unauthenticated add/remove request fails without persistence mutation and produces an actionable UI error.

## SCN-010 Backend failure

A transient add/remove/list failure produces a real error state and leaves the last confirmed saved state intact.

## SCN-011 Ownership isolation

Two authenticated users cannot observe or mutate each other's shortlist records.

## SCN-012 Integration contract

Results action → authenticated API → persisted record → Saved reload is covered by an executable integration test.

# Out of Scope

- Booking, viewing requests, messaging, negotiation, or agent communication.
- External portal synchronization or crawling.
- LLM ranking, recommendation changes, or Top-3 decision briefs.
- Changes to the SPEC-010 search contract, listing evaluator, or Results filtering/sorting semantics.
- Anonymous or cross-user saved lists.
