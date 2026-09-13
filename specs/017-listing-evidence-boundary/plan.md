# SPEC-017 Implementation Plan

## Deliverables

1. Add a recommendation-pollution fixture and parser boundary regression tests.
2. Release `shichengzufang-html-v5` with strict own-listing tag selection.
3. Split textual provenance and enrich availability, policy, official lookup, and photo evidence metadata.
4. Add a read-only v5 audit command with raw SHA-256 verification.
5. Make material revisions for existing core listings explicitly reviewable while unchanged revisions remain read-only.
6. Update Admin Review labels and confirmation copy to distinguish new imports from existing-listing observations.
7. Add migration `20260913_0020`; prove upgrade/downgrade contract before applying to local UAT.
8. Run focused tests, full local validation, a real stored-evidence audit, and rollback-only database transaction proofs.

## Non-Destructive Execution

- No data reset and no mutation-based backfill.
- No approval of the dry-run result set.
- No deletion or replacement of immutable revisions/raw objects.
- No external LLM, geocoder, POI, or route call.
- Runtime restart only after migration and all required local checks pass.

## Rollback

1. Stop the local Worker to prevent new v5 revisions during rollback.
2. Downgrade Alembic from `20260913_0020` to `20260913_0019`.
3. Deploy the previous application revision and restart API/Web/Worker.
4. Keep any already-created v5 raw/revision history; do not delete it. Pending v5 Review items can be rejected or left pending.
5. Verify source snapshot reports parser v4 and API health remains 200.
