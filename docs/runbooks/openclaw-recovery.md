# OpenClaw recovery and project handoff

Verified on 2026-11-01 (Asia/Singapore).

## Git and acceptance authority

The old `feature/SPEC-036-rental-constraint-fidelity` checkout was 71 commits
behind the current main history. Its two planning commits remain on that branch.
Current product baseline is PR #169 / `34e7f3f577049f19ed0fe7840dbeca47466cff79`.
The historical OpenClaw candidate `b04cbbcca7bf8381b6d134f40d4516c63da0ab79`
has the same tracked content as that merge.

SPEC095's current acceptance scope is local named-account core. Its final receipt
and 18 referenced proof hashes were checked, together with the merged PR and four
successful CI checks. See the final entry in the SPEC095 evidence document.
Advanced comparisons/routes, latency targets and global production admission are
not passed by that receipt. Preserve earlier failed trials as failed evidence.

## Observed OpenClaw failures

OpenClaw and its Codex plugin were both version 2026.10.5, with no reported version
drift. The gateway had remained alive for more than eleven days. Logs showed
repeated native-child completion retries, stale submission ownership, worker task
capacity errors, SQLite admission delays and a completed session left processing.
The event loop was degraded and a cron-list RPC timed out. These observations
explain the apparent stalls; they do not prove a particular upstream code defect.

An older continuation job also recorded a checkpoint-script `Bash failed` error.
Its later successful run and final closure receipt show that its current disabled
state is intentional: the local-core work was delivered. Do not automatically
enable it based on stale pending text in historical checkpoints.

Separately, memory's default OpenAI embedding request returned HTTP 401. There
were 115 eligible memory files but zero indexed files/chunks. This is independent
of conversational model authentication and should not be fixed by changing the
project's model grants or exposing credentials.

## Recovery applied

1. Created consistent SQLite backups of both the shared and agent databases and
   copied the OpenClaw configuration to a private timestamped backup directory.
2. Requested a safe restart. Stale active work deferred it, so a native forced
   restart drained work within the service shutdown allowance while preserving
   the LaunchAgent definition. No session database was deleted or manually edited.
3. Health recovered to `event loop: ok`; a later safe restart preflight reported
   zero active work and no blockers.
4. Explicitly set `memory.search.provider` to `none`, validated configuration,
   and indexed all 115 memory files using local full-text retrieval. This restores
   keyword recall without a working embedding credential. Semantic/vector search
   is intentionally unavailable in this mode. Original memory files remain intact.
5. Updated local current-project pointers and the acceptance-task header to refer
   to the completed SPEC095 core delivery, preserving all historical entries.

Use `openclaw health`, `openclaw gateway status --json`, and
`openclaw memory status --json` to inspect future incidents. Use the supported
`openclaw gateway restart` flow rather than killing processes or clearing databases.
Restore semantic recall only after the embedding provider's authentication is
qualified. No upstream package code was patched; recurrence under new sustained
work requires fresh logs, not a claim of permanent resolution from one restart.

## Local presentation follow-up

The follow-up branch derives no Studio classification from a bedroom count and
shows missing/uncertain counts and monthly rent as unverified. Existing eligibility
and source facts are unchanged. Validation: 169 Web tests, ESLint, Next.js production
build, API Ruff, 89 framework tests, 42 framework qualification tests, and the Web
production dependency audit passed. Backend source is unchanged; the 7,280-test
backend result belongs to the verified baseline receipt, not a new run here.

These follow-up changes are local work and have not been pushed, merged or deployed.
