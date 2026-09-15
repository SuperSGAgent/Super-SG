# Super SG production runbook

## Launch gates

Do not direct commercial traffic until all gates are evidenced in the target environment:

- `/health` and `/ready` return 200 from the deployed SHA.
- Database revision exactly matches the application's expected revision.
- Acquisition and route workers are healthy and fresh; stale leases are zero.
- Storage, model and route capabilities required by the launch plan are configured through the deployment secret manager.
- Backend, Frontend, Framework and Security checks are green for the deployed SHA.
- An encrypted database backup less than 24 hours old has a verified SHA-256 checksum.
- An isolated restore drill completed within 30 days and met RTO ≤4 hours.
- Admin Governance loads from a fresh Chrome tab with no page or console errors.

Provider credentials and production infrastructure are separate operator actions. Never paste secrets into Git, issues, chat, screenshots or run logs.

## Deploy

1. Record the current production SHA and database revisions.
2. Create and verify an encrypted backup before a migration.
3. Drain new background work. Allow running leases to finish or expire; do not delete jobs.
4. Deploy the reviewed SHA, run Alembic to its exact expected head, and restart API, Web, acquisition Worker and Route Worker.
5. Verify `/health`, `/ready`, administrator operations status, CORS and worker heartbeat freshness.
6. Run a bounded smoke task. Confirm no raw prompts, secrets or private coordinates appear in operational logs.

## Rollback

1. Stop new traffic and background claims.
2. Record the failure, affected SHA and active migration.
3. If the migration is declared reversible, explicitly downgrade one verified revision. Otherwise restore the pre-deploy backup into an isolated database first and follow the incident decision.
4. Deploy the prior reviewed SHA and restart all four services.
5. Confirm readiness, worker heartbeats, queue leases and data counts before restoring traffic.

Never run an unbounded destructive command, restore directly over the only production database, or infer rollback success from process liveness alone.

## Backup and restore drill

Use PostgreSQL client utilities matching the server major version. Set `umask 077`; write the dump to encrypted storage. A representative procedure is:

```sh
umask 077
pg_dump --format=custom --no-owner --no-privileges \
  --exclude-table-data=public.spatial_ref_sys \
  --file super-sg.dump "$DATABASE_URL"
shasum -a 256 super-sg.dump > super-sg.dump.sha256
shasum -a 256 -c super-sg.dump.sha256
createdb "$RESTORE_DRILL_DATABASE_URL"
pg_restore --no-owner --no-privileges --exit-on-error --dbname "$RESTORE_DRILL_DATABASE_URL" super-sg.dump
```

`spatial_ref_sys` is PostGIS-managed reference data and is recreated by the extension; do not copy it as application data. The restore target must be a newly created, isolated database whose name includes `restore_drill`; it must never equal the source URL. Verify migration revision and critical table counts, record start/end time and checksum, then drop only that exact drill database.

## Monitoring and response

- `/ready`: page after three failures in five minutes.
- Required worker heartbeat older than 45 seconds: restart only the affected supervised process, then inspect leases before retrying work.
- Stale acquisition or workflow lease: preserve the row, inspect error evidence, and use the existing bounded retry/cancel controls.
- Monthly model budget: warn at 80%; the existing governance control blocks at 100%.
- Backup age over 24 hours or restore drill age over 30 days: block release.
- Provider outage: preserve cached evidence, show unavailable/unknown semantics, and never synthesize routes, amenities or model output.

## Initial objectives

- Recovery point objective: at most 24 hours of committed data loss.
- Recovery time objective: restore core read/write service within 4 hours.
- Readiness detection: within 5 minutes.
- Worker liveness detection: within 45 seconds.
