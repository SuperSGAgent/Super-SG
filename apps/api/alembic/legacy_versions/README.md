# Archived pre-acquisition media branch

These four unmodified revisions were a parallel branch from `20260826_0004`.
The active acquisition chain already introduces shared-room and media tables in
`20260909_0007` through `20260909_0010`. Applying both branches would repeat DDL.
They are retained here for forensic inspection, outside Alembic discovery.

The supported chain is `versions/`, ending at `20261011_0036` in SPEC-044.
No database is stamped, rewritten or migrated by moving these files. A database
recording a `20260903_*` revision needs a separately reviewed bridge after schema
comparison and backup; do not stamp it to the active head or merge both heads.
The inspected local business database records `20260915_0035`, not this branch.
