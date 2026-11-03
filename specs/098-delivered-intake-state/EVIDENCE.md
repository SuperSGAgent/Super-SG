# SPEC098 verification

Original five messages and observed model proposals are preserved in the test
fixture without task/account IDs. The actual failure was a rejected household
quantity proposal despite a delivered canonical party question. The change
projects only `_canonical_intake_delivery` into existing advisor questions before
`add_response_data` writes consultation state. No numeric validator was relaxed.

- `delivered-intake-098-v3`: 74 passed, 25.92 s; three model transports,
  cold HTTP turns, exact short-answer persistence, idempotent replay, unrelated
  and interrupted short-answer rejection, pending goal boundaries, readiness,
  original alternative discovery and source verification regressions.
- Ruff across API source/tests and `git diff --check`: passed.
- Real model on isolated task using the original five inputs: all persisted
  responses match cold records. Turn 3 stores exact evidence `1`, performs four
  tools, and delivers two source-bound advertisements with measured reference
  commutes and explicit unresolved conditions. No failed model calls. Turn 4
  answers the whole-unit question; turn 5 saves the independent-room choice.
- Test-only fixture initially exhausted its scripted response queue for negative
  controls; supplied explicit timeout outcomes for expected repair attempts and
  reran. No production exception handler was changed to hide that fixture error.

Private original capture and real-model evidence remain outside the repository
under `~/.local/share/super-sg-user-task-repair-20261103/` in
`new-user-failure/` and `intake-098-candidate-1/` respectively.
Frontend source and build unchanged; this is a backend-only release.
