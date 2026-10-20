# SPEC-060 delivery evidence

## Verified local gates

- Complete backend: 1135 passed; separately guarded contact PG suite: 7 passed.
- Web: 154 passed; ESLint, production build and Ruff `check .` passed.
- Production Web dependency audit: zero vulnerabilities; dependency locks unchanged.
- Existing migrated-schema PG tests verify stale source projection, manual and
  scheduled new jobs, retained old snapshot/checkpoint, manual-only scheduling,
  sequence repair without row changes or rewinding, and late worker failure
  preserving pause/cancel.

## Actual UAT (complete-inventory copy, Web3500/API8500)

- Real reviewer password session, not a synthetic admin token.
- Chrome Collection plan advertises current v6; offline worker warning verified.
- Chrome created bounded job 283c3831-5f85-465b-9bd5-4f4dc4d834e9 (one item,
  one page, two-second interval). Confirmed queued while worker absent, then
  running and completed after starting actual acquisition consumer.
- One real Shicheng record persisted in an immutable v6 revision. Authenticated
  storage read matches raw byte count (43,284) and SHA256. This item had no photos;
  no new-media download claim is made. Seventeen unknown-publication pinned
  pages were excluded, not fabricated as current publication evidence.
- Partial coverage is explicitly false/`bounded_or_partial`; source watermark
  and disappearance logic do not advance. Core remains 228/213 published.
- During live acceptance, event insert failed because restored sequence was 1
  behind historical max 668. Migration0046 fixed the demonstrated cause; prior
  failed request and all historical evidence retained. Existing snapshots intact.

## Runtime handoff requirements

The required serving processes include API, Web, route worker, public enrichment
worker **and acquisition worker** (`apps/api/.venv/bin/acquisition-worker` from
this same checkout/env/database). The acquisition worker must retain its own
unique instance ID and all persisted source schedule flags; never enable copied
schedules merely to prove liveness. Backend-only membership credentials and the
single owner/task model experiment remain unchanged.

## Delivery status

Protected PR, exact final-head CI, merge receipt, main0046 migration and serving
process/browser proof are tracked in the private SPEC060 evidence directory.
Not complete until these terminal gates have been collected.
