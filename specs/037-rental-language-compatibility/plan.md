# SPEC-037 implementation plan

Baseline: `799e33e`; tag `codex/baseline-rental-language-compatibility-20261012`.
Branch: `codex/rental-language-compatibility`, in the retained managed implementation worktree.
The primary business checkout remains untouched. Original SPEC-036 files remain frozen.

1. Add failing domain and full-dialogue regressions for the reported omissions and partial recovery.
2. Add small backend language helpers and a proposal-recovery service. Route handlers only delegate.
   Update model guidance, bounded diagnostics and existing unsupported lease screening.
3. Run relevant domain/API/permissions/search/history regressions, Ruff and unchanged frontend tests.
4. Use a dedicated source allowlist and per-file hashes to back up the current SPEC-036 acceptance
   runtime, apply this follow-up, and provide rollback to that exact version. No fixture/DB backfill.
5. Run disposable PostgreSQL and retained-browser acceptance; document evidence and local Git commits.

Rollback order: guarded runtime rollback first, then Git revert of implementation commit(s).
Keep existing data and all accepted dialogue history. No force reset or remote actions.
