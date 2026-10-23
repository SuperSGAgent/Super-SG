# Bounded adviser route observation

- Entry: owned active find-home task, observed/currently revalidated candidate,
  typed destination anchor and unchanged base preference revision.
- Staging: an accepted typed proposal may be used for one read-only calculation.
  It is not a preference commit. Final reply validation/atomic commit remains the
  only writer of business preferences.
- Endpoints: published precise origin only; no area centroid. Compound postal text
  can retrieve candidates, but needs explicit endpoint confirmation. No guessing
  among campuses or overriding conflicting street/building text.
- I/O: no task write lock during address-provider I/O; re-fence before saving the
  destination observation. Release destination-write locks before route I/O.
- Cost: one candidate/one route scenario, existing durable provider reservations,
  circuit and fixed provider endpoint. Unsupported mode/time returns no minutes.
- Evidence: provider cache receipt, exact endpoints/geo versions, travel scenario,
  catalog, tenant, task, semantic need identity, originating linear revision, TTL.
  Adviser snapshots may retain this immutable receipt across the final no-op
  revision only after all fences are re-proven. Original API revision fences remain.
- Presentation: one reference departure is not an all-times hard-limit guarantee;
  ad availability and current vacancy remain separate. Every numeric travel clause
  needs the exact cited observed measurement (or explicitly attributed user goal).
- Failure/reset: no invented result or partial preference write; invalid/expired
  observations do not authorize current claims. Reset removes request-local refs.
- Rollout: policy off by default. Revert the local trial release to disable the tool;
  do not claim older code understands new observation bindings. No schema migration.
- Acceptance: mocked providers prove contracts only. Successful OneMap route UAT
  requires a valid existing credential; authentication failure blocks that evidence.
