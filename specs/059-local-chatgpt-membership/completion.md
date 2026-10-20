# SPEC059 acceptance record

## Local implementation and scope

Personal local membership adapter, independently authorized credential record and
refresh, Responses stream completion and structured-output validation, exact
account/task/release allowlist, no global activation and no paid fallback. Existing
database schema remains 0045; no migration, data reset or original-account grant.
Normal task resolution remains qwen-plus. No advisor-loop redesign or fine-tuning.

## Verified local gates (2026-10-20)

- Ruff exact repository check passes.
- Full general backend suite: 1119 passed after the final source changes.
- Protected-contact PostgreSQL suite: 7 passed separately against its required
  explicitly disposable database. Do not run this suite on the ordinary database.
- Web regression suite: 154 passed; ESLint and production build pass.
- Locked Python production dependencies and Web production audit: no known
  vulnerabilities. Development dependencies are not claimed vulnerability-free.
- First isolated checkout build failed because Turbopack cannot resolve dependencies
  through a node_modules symlink outside its root. Local npm ci corrected the
  environment; the subsequent complete build passed. No build-config workaround.
- The first full backend attempt used the wrong disposable-database naming guard,
  origin and lacked a local alembic executable. Correct environments and uv sync
  were established, then full suites rerun; isolated passes were not substituted.

## Real provider and application evidence

- Independent OAuth permission, validated ID token, model catalog, then a completed
  GPT-6.1-Sol Responses request proved personal access. Catalog visibility alone
  was not called proof. No API key or recharge was used.
- Actual password session from the existing reviewer account, not a synthetic
  administrator token. Anonymous owned-task read401, other real account404,
  reviewer acquisition inventory200, production release activation403.
- Real app rental turn initially returned200 but fell back: terminal output was
  empty after text had already streamed. Fixed bounded accumulation while still
  requiring completed status, rejecting partial/error streams. Real app rerun
  recorded GPT-6.1-Sol, extraction_status=model, fallback_used=false and token usage.
- Real Chrome then exposed deterministic repair falsely adding residence=Orchard
  on a budget correction with unchanged destinations. Failed workflow and state
  remain retained in the labelled test task. Added role-aware reference boundary,
  no-op literal recovery and upper-limit suffix regressions. The fresh initial
  app turn now records hard budget2000, schoolNUS, frequent destinationOrchard and
  soft commute45 without degradation. Fresh real Chrome correction now records extraction_status=model, no fallback,
  hard budget1800, preserved NUS/Orchard/frequency/soft commute45 and no
  location.area. Historical failed runs remain retained. Protected delivery
  is recorded only after its results.

## Environment preservation

Docker was not running and the old database container's one-shot initdb command
could not restart an existing cluster. The stopped container was preserved in a
local private image before starting a separate normal-postgres container from it.
No cluster was emptied or reinitialized. Full database228 listings/8 tasks/0045
was recovered, then cloned to an independent comparison database. Main3300/8300
and its two dedicated workers were restored on unchanged main and original full
database; membership disabled there during isolated validation. Test3400/8400
uses the cloned inventory, existing55321 authentication and only labelled new
tasks. Original54322 business database and original account roles remain untouched.

## Delivery state

PR/remote final-head checks, protected merge and formal-main verification pending.
Do not describe this record as a completed intelligence upgrade. The result is
bounded model connectivity plus the specifically reproduced repair correction;
broader consultation quality still requires representative multi-turn evaluation.
