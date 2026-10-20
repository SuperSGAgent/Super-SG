# First corrective batch — truthful rollout measurements

This is a safety/correctness prerequisite, not a claim to implement the complete intelligent planner or memory system. Product objective confirmed: renter fit and decision quality, not conversion. New memory behavior remains subject to the ongoing one-question-at-a-time grill-me interview.

## Storage and history

Migration20261020_0041 after0040 adds `quality_evidence`JSONB. Original three booleans are archived under `legacy_unmeasured`; assumed tool success/no-violation becomesNULL. Historical adverse reports remain conservatively blocking, not silently cleared or promoted to evidence of positive quality. New ORM/DB defaults cannot fabricate tool success or zero violations. Populated quality history refuses downgrade; empty public/extensions layout roundtrips remain supported.

## Runtime and gate

`record_observation` records actual generation/structured outcome and usage. Missing tool result staysNULL; model timeout no longer self-reports a failed tool that never ran. Hard-condition/grounding quality isNULL until an outcome evaluator actually measures it. No public client API can submit these observations.

`evaluate_rollout_observations` uses strict booleans, reports per-dimension measured/unmeasured counts, nullable rates/violation counts and explicit measurement scope. Missing/string/numeric stand-ins fail execution coverage; they are not zeros. A partially measured set cannot pass full canary/production coverage. Unknown tools produce `execution_quality_unmeasured`, not a false below-threshold rate measurement. Known safety violations block all stages.

Shadow checks are explicitly `shadow_generation_only`: generation, format, latency and samples; existing release offline qualification and authorized task scope still apply. It does not execute target tools, so their success/safety cannot be inferred from baseline activity. Canary/production advancement requires complete measured execution/safety/grounding. This batch intentionally does not create a dummy evaluator to unblock those gates; independent terminal outcome/result binding remains a following correction. Current active releases are not deactivated or rolled back.

GET `/api/v1/admin/rollouts/{id}/observations` preserves nullable values and additive audit evidence. Gate metrics retain existing keys with nullable quality values plus measurement coverage/scope. Admin UI explains why valid JSON does not prove safe task execution. Existing scopes/auth/phase transitions and all source/tenant/private-route boundaries remain unchanged.

## Next independent corrections

Bind terminal tool outcome and evidence-grounded task checks to exact served target release/run/version, include failed/replayed outcomes and coverage denominators; shadow target quality must not borrow baseline tools. Improve allowed strategic proposals, control routing and memory/feedback according to confirmed product decisions. Never call these follow-ups implemented by adding nullable columns or writing this contract.
