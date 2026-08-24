# SPEC-010 Product Contract

# Objective

Connect the existing Rental Intake and Results UI to the persisted-listing backend through one authenticated, deterministic search flow.

# Scope

- `POST /api/v1/listings/search` for authenticated search requests.
- Read persisted active listings and select each listing's latest observation deterministically.
- Return normalized listing fields, field-status evidence, and deterministic backend screening results.
- Send supported Rental Intake criteria from the web client to the backend.
- Transfer the successful search response through sessionStorage to the Results route.
- Drive Results loading, error, empty, and populated states from the backend search response.
- Support budget, bedrooms, and move-in criteria in the integrated request contract.
- Preserve the existing Results filter/sort behavior over the returned collection.
- Preserve direct Results access with the existing mock dataset as an explicit development/demo fallback.
- Enforce backend bearer authentication and the dedicated `listing:search` permission.
- Add backend route/service tests and frontend integration-contract tests/build validation.

# Invariants

## INV-001 Search is authenticated and permission-scoped

The search endpoint requires a valid bearer token and the dedicated `listing:search` permission; missing, invalid, or insufficient credentials fail before database search.

## INV-002 Search reads only active persisted listings

The search service excludes listings marked unavailable and does not crawl external portals or synthesize inventory.

## INV-003 Latest observation selection is deterministic

Each returned listing uses its persisted latest observation according to the existing observation ordering contract.

## INV-004 Response preserves normalized fact status

The response returns normalized listing fields together with explicit field status so missing, ambiguous, and invalid facts are not silently converted to known values.

## INV-005 Backend screening is deterministic

The backend evaluates the requested criteria against the selected observation using the frozen `spec-004-v1` screening rules and returns evidence-bound decisions.

## INV-006 Supported criteria have one request mapping

Budget, bedrooms, and move-in constraints map from Intake to the backend request without changing their hard/soft strength or numeric/date meaning.

## INV-007 Intake Search calls the backend

Submitting valid supported Intake constraints performs a network request to the configured search endpoint and does not use the former timer-only mock outcome.

## INV-008 Backend states are surfaced honestly

Loading, transport/auth/server failure, zero-result, and populated responses are derived from the backend request result; no manually selected demo state may claim to be an API outcome.

## INV-009 Successful response reaches Results unchanged in session scope

After a successful search, the client stores the response contract in sessionStorage and Results consumes that collection and its evaluations.

## INV-010 Filters and sort operate on the returned collection

Existing status filters and sort modes operate on the backend-returned evaluated listings when a search session exists.

## INV-011 Direct Results mock fallback is explicit and bounded

Direct navigation without a search session may use the existing deterministic mock dataset, but it must not be presented as backend inventory.

## INV-012 Existing SPEC-001–009 and Framework contracts remain unchanged

The implementation does not modify Framework files, prior SPEC contracts, database migrations, or the existing canonical SPEC-009 candidate.

## INV-013 Integration excludes unrelated product capabilities

No portal crawling, LLM ranking, persistent shortlist, messaging, booking, negotiation, or SPEC-011 implementation is introduced.

# Scenarios

## SCN-001 Authorized search returns persisted results

With a valid token and supported criteria, `POST /api/v1/listings/search` returns active persisted listings with normalized fields and screening decisions.

## SCN-002 Unavailable listings are excluded

An unavailable persisted listing is not present in the search response.

## SCN-003 Latest observation is used

A listing with multiple observations is returned using the deterministic latest observation and its matching evidence.

## SCN-004 Missing evidence is visible

A listing whose selected observation lacks a requested fact returns explicit unknown/missing evidence and is not falsely reported as a hard pass.

## SCN-005 Authentication failure is bounded

Missing, invalid, or insufficient bearer credentials produce the documented 401/403 response without executing search.

## SCN-006 Intake sends supported constraints

The user enters budget, bedrooms, and/or move-in requirements, presses Search, and the browser sends the mapped criteria to the backend.

## SCN-007 Backend success reaches Results

After a successful response, the client stores the search session, navigates to Results, displays the returned constraints/listings, and applies existing filters/sort to that collection.

## SCN-008 Backend failure reaches an error state

A network, auth, or server failure produces an actionable Intake error state and does not navigate with fabricated results.

## SCN-009 Empty backend response reaches an empty Results state

A successful response with zero listings produces an empty Results state rather than the populated mock dataset.

## SCN-010 Direct Results remains a demo fallback

Opening Results without a stored search session shows the existing mock fallback with an explicit mock-data disclaimer.

## SCN-011 Unsupported Intake-only constraints are bounded

Constraints outside the integrated budget/bedrooms/move-in contract are not silently claimed to have been evaluated by the backend.

## SCN-012 Existing routes and prior behavior remain compatible

Home, Rentals, Results, Saved, and Settings routes continue to build and render within the existing shell.

# Out of Scope

- External portal crawling or live inventory acquisition.
- LLM ranking, recommendations, or final rental decisions.
- Persistent database shortlist or Saved-page persistence.
- Messaging, booking, negotiation, viewing coordination, or CEA verification.
- Changes to Framework v0.3.8 or SPEC-001–009.
- SPEC-011 implementation.
