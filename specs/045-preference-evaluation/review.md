# Evidence — in progress

- Baseline main a233da4; separate clean worktree super-sg-phase-ab-m1.
- M0 PR112 merged after four terminal-success CI checks. Formal main was restarted
  at3300/8300 and health/ready200 verified. Original business/retained stacks untouched.
- This milestone is not complete until tests, PR/CI, main and real serving checks pass.

## Observed local results

- Complete backend after final foundation changes: 894 passed plus strict contact
  suite 7 passed = 901; no skips. New foundation subset: 32 passed.
- Ruff passed. Web regression: 137 passed after the browser-found invalid-draft fix.
- ESLint/build passed; production audit clean (same locked production dependencies
  as M0). Framework test/validation/qualification passed; qualification42.
- Release migration test covers fresh public/extensions layouts through0037 and
  downgrade/re-upgrade; new trigger preserves original observation provenance.
- Model/fallback equality regressions exposed wall-clock use in pure validation;
  resolved by injecting accepted_at from the atomic commit layer.
- Partial historical schema fixtures were upgraded to the current complete graph,
  not weakened or silently skipped. Production schema changes remain migration-only.

## Actual Chrome UAT (isolated fixture, no live LLM claim)

- Worktree super-sg-phase-ab-m1 serves3400/8400; separate local disposable database
  phase_ab_m1_uat on56332. Existing business and retained acceptance databases untouched.
- Existing isolated owner test account signed in through actual UI. Seeded an
  explicitly labelled fixture draft through the normal authenticated task API;
  this is controlled UI data, not a claimed model extraction or real-market listing.
- Real selects: cooking false→true; two-person permission true→false with price2200
  correctly disables publish and explains conflict; true restores valid publication.
- Actual file upload displayed two protected640px fixture previews. Model analysis
  was intentionally unavailable and the UI stated that honestly.
- Initial upload during invalid draft produced422 on an automatic owner-chat call.
  Fixed frontend preflight, repeated the exact invalid-draft/media operation: media
  saved, clear correction guidance, zero owner-chat requests and no422 in the new flow.
- Actual publish click succeeded. SQL verified one canonical observation/projection:
  landlord=false, two occupants=true, two-person rent2200, utilities=true,
  cooking=true, private bathroom=true. Task edits persisted via authenticated PUT200.
- 390px document width390, both protected images decoded, no horizontal overflow.
- Page errors empty. New error-level console entries0 relative to fresh baseline.
- Publication and task requests were inspected; secrets/signed URLs are not copied
  into Git. Screenshots retained in the private browser artifact directory.

PR/remote CI and formal-main verification remain pending until actually observed.
