# SPEC097 validation evidence

Original deployed base: `843d082870cd33e3ed1a25ab8f46d4c699b314a9`.
The user's original task was read only; all model probes used separately created
owned test tasks. Private transcripts and receipts are kept locally under
`~/.local/share/super-sg-user-task-repair-20261103/` and are not committed.

## Observed failures and fixes

- Original fourth turn “不合适，还有别的选择吗” was incorrectly denied because
  nominal 别的 matched the prohibition guard. The attempted full-schema repair
  exceeded its existing input allowance. The accepted-goal projection also
  disabled existing fresh-read coverage.
- Candidate 1 advanced to twelve distinct new detail IDs but returned only a
  question. It did not pass useful-delivery acceptance.
- Candidate 2 delivered one pending card on turn three and two new pending cards
  on turn four. Its cumulative source follow-up still failed scope binding.
- Candidate 3 preserved the approximate S$1500 budget, one occupant and shared
  rental mode across the original four inputs; turns three/four delivered
  source-bound pending cards. Its cumulative follow-up bound correctly but only
  read two of three sources, exposing string/UUID attempt tracking starvation.
- Candidate 4, on the same isolated task after the scheduler fix, made one model
  call and three successful source-detail calls. All three requested sources
  were delivered, with no search or route calls, no execution blockers and no
  delivery rejection; the source-inspection goal was `delivered`. This is not a
  claim that housing suitability, commute or current availability is confirmed.

Each real candidate retained a source hash manifest and private request/response
files. Original four-turn responses were checked against persisted cold turns.
Synthetic continuations are explicitly labelled and are not user preferences.

## Automated verification

- `owned-discovery-097-v19`: 692 passed, including real HTTP/persistence/replay,
  JSON/native/Responses transports, pending cards, exact source follow-ups,
  polarity/ownership controls, history scope, route holds, semantic revision,
  progressive delivery and existing source/price validation.
- Added compiler regression reproduces the third-source starvation with one
  remaining slot; the compiler now returns the third UUID rather than stopping.
- Final follow-up run: `owned-discovery-097-v21`: **693 passed**, exit 0,
  57.37 seconds (same suites plus the new test). Log SHA256:
  `ea62031a1603f7dc839f9b051689ff543757799068f202488798d9ad1a0d74e9`.
- Ruff on all API source/tests and `git diff --check` passed.

No database migration, dependency, frontend or infrastructure changes. The
existing frontend build is reused because its complete source is unchanged.
Full backend suite was not rerun for this scoped follow-up; targeted suites above
exercise the modified execution and delivery boundaries.
