# QA-001 Verification Report

## Verdict

**FAIL — the current candidate does not contain the SPEC-011 backend implementation or its dedicated backend tests.**

- Candidate HEAD: `4cef5fa054d9485dbbcc583fbaff84e8dc8bcdbe`
- Frozen semantic input: `a5b59f7f7c1e2854e2c32b37ae6b820856d270ed0d7fb6fc213a8029e1beb91c`
- Verification date: 2026-08-26 (Asia/Singapore)
- Scope: verification only; no implementation, test, Framework, or frozen SPEC input was modified.

The BUILD-001A commit (`4201800d`) and BUILD-001B commit (`73baa9fc`) are ancestors of HEAD, but merge commit `875cc97` removed the shortlist migration, backend domain/route/service modules, and the dedicated shortlist backend tests. The current API tree therefore has no `/api/v1/shortlist` implementation to receive the frontend requests.

The focused frontend source-contract suite passes 13/13 assertions. Those checks establish frontend wiring only; they do not execute an authenticated API, PostgreSQL persistence, cross-user authorization, or a Saved reload against stored records. Consequently they are insufficient to satisfy QA-001 or SCN-012.

## Observed commands and results

| Command | Result |
|---|---|
| `git rev-parse HEAD` | PASS; returned `4cef5fa054d9485dbbcc583fbaff84e8dc8bcdbe`. |
| `git merge-base --is-ancestor <BUILD commit> HEAD` for BUILD-001A, BUILD-001B, and BUILD-002 | PASS; all three recorded build commits are ancestors of HEAD. |
| `git ls-tree -r --name-only HEAD \| rg 'shortlist\|202608.*0003\|qa-report'` | FAIL evidence; only the two frontend shortlist files and SPEC files were present before this report. No backend shortlist file or migration was present. |
| `git show -m --name-status 875cc97 -- <shortlist backend paths>` | FAIL evidence; reports deletion of `20260825_0003_shortlist.py`, domain, route, service, and three dedicated backend test files, plus modification of persistence models. |
| `sha256sum specs/011-shortlist-persistence/{spec.md,plan.md,tasks.yaml}` | PASS; hashes exactly match frozen manifest: `af0f2d...`, `a6c7b1...`, `07597a...`. |
| `node --test src/lib/build002-shortlist-integration.test.mjs` (from `apps/web`) | PASS; 13 tests passed, 0 failed. These are source-pattern contract assertions, not runtime end-to-end tests. |
| `node --test src/lib/*.test.mjs` (from `apps/web`) | FAIL; 17 passed, 1 failed. `listing-regressions.test.mjs` could not resolve extensionless import `./mock-listings` under Node 24.19.0. |
| `npm run lint` (from `apps/web`) | BLOCKED; exit 127, `eslint: command not found` because frontend dependencies are absent. |
| `npm run build` (from `apps/web`) | BLOCKED; exit 127, `next: command not found` because frontend dependencies are absent. |
| `uv run pytest -q` (from `apps/api`) | BLOCKED; uv could not access `/Users/rookie/.cache/uv/.../.git` under the sandbox. |
| Isolated temporary `uv run --no-project --with ... pytest -q apps/api/tests` | BLOCKED; dependencies were not locally available and restricted network/DNS prevented fetching `psycopg` from PyPI. No candidate file was written. |
| `python3.13 -c 'import fastapi, sqlalchemy, pytest'` | BLOCKED; `fastapi` is not installed in the system interpreter. |
| `git diff --name-only b17305b..HEAD -- specs/001-* ... specs/010-rental-search-functional-integration` | PASS; no frozen SPEC-001 through SPEC-010 path was reported. |

## Invariant assessment

| Invariant | Status | Evidence |
|---|---|---|
| INV-001 Authenticated ownership | FAIL | No backend shortlist read/write endpoint or ownership enforcement exists at HEAD. |
| INV-002 Backend persistence truth | FAIL | Frontend calls a backend API and avoids browser storage, but that API is absent at HEAD. |
| INV-003 Idempotent add | FAIL | Frontend POST shape is asserted; no persisted uniqueness/idempotency implementation or executable backend test remains. |
| INV-004 Idempotent remove | FAIL | Frontend accepts DELETE 204; no backend remove behavior exists at HEAD. |
| INV-005 Listing ownership boundary | FAIL | No backend validation of listing identifiers exists at HEAD. |
| INV-006 Missing and inactive truth | FAIL | Frontend presentation passes static assertions, but the backend cannot return persisted missing/inactive records. |
| INV-007 Results synchronization | PARTIAL | Static frontend assertions cover retaining last confirmed state on mutation failure; no runtime API failure check ran. |
| INV-008 Saved refresh persistence | FAIL | Saved reload wiring exists, but no backend persistence endpoint exists to reconstruct state. |
| INV-009 Honest UI states | PARTIAL | Static assertions cover loading, unauthorized, error, and empty branches with no demo selector; runtime states were not exercised. |
| INV-010 Stable response contract | FAIL | Frontend normalization expects the fields, but there is no backend response contract at HEAD. |
| INV-011 Authorization failure safety | FAIL | No shortlist auth boundary exists at HEAD; mutation safety cannot be established. |
| INV-012 Existing feature compatibility | PARTIAL | No frozen SPEC-001–010 path changed in the inspected range, and focused frontend SPEC-010 assertions passed; the broader frontend suite failed and lint/build could not run. |
| INV-013 Scope containment | PASS | Inspection found no SPEC-011 booking, messaging, negotiation, external portal sync, ranking, or Top-3 behavior added. Existing earlier requirements-domain LLM types are unrelated to this shortlist slice. |

## Scenario assessment

| Scenario | Status | Evidence |
|---|---|---|
| SCN-001 Add from Results | FAIL | UI wiring exists; backend add endpoint is absent. |
| SCN-002 Remove from Results | FAIL | UI wiring exists; backend remove endpoint is absent. |
| SCN-003 Duplicate add | FAIL | No executable persistence/idempotency implementation at HEAD. |
| SCN-004 Saved revisit | FAIL | Saved reload wiring exists but has no backend store to load. |
| SCN-005 Empty Saved | PARTIAL | Empty-state source assertion passes; authenticated runtime response was not executable. |
| SCN-006 Missing listing | FAIL | Presentation source assertion passes; backend missing-record behavior is absent. |
| SCN-007 Inactive listing | FAIL | Presentation source assertion passes; backend inactive-record behavior is absent. |
| SCN-008 Unauthorized read | FAIL | UI classification exists; backend unauthorized read behavior is absent. |
| SCN-009 Unauthorized mutation | FAIL | UI error path exists; backend non-mutation guarantee is absent. |
| SCN-010 Backend failure | PARTIAL | Frontend source preserves confirmed state; runtime list/add/remove failures were not exercised. |
| SCN-011 Ownership isolation | FAIL | No backend implementation or two-user authorization test exists at HEAD. |
| SCN-012 Integration contract | FAIL | The passing frontend test checks source text only. No executable Results → authenticated API → persisted record → Saved reload test exists at HEAD. |

## Required disposition

QA-001 must remain failed. Restore/integrate the already-recorded BUILD-001A and BUILD-001B backend candidate content into the exact candidate without losing it in Framework merges, then rerun the dedicated backend model/service/API suites on supported PostgreSQL and the frontend lint, type/build, regression, and executable end-to-end checks. This report does not authorize or perform that implementation repair.
