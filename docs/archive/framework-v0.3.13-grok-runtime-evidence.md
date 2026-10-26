# Framework v0.3.13 Grok BUILD Runtime Evidence

Framework routing baseline: `1cfbcdf496fcabc87e6c6483a43bf65adf75fae0`

The Grok BUILD runtime uses xAI Responses API function calling. The runner executes only brokered tools in the disposable worktree; the provider cannot directly access the host shell, credentials, or paths outside the task scope. Candidate integration commits remain runner-owned for normal BUILD tasks.

## Qualification

- Provider: Grok via xAI Responses API
- Resolved session-turn limit: 20
- Observed session turns: 12
- Resolved tool-call limit: 60
- Observed tool calls: 11
- Approval mode: `brokered_worktree_tools`
- Last tool: `commit_candidate`
- Termination: `completed`
- Result: `PASS`
- Qualification candidate commit in temporary workspace: `2a0b5f94257b9af47f95052ecbb545671cf561d2`

The smoke task inspected and read a file, wrote implementation/test files, ran a Node test, executed git status/diff, and created a candidate commit. The temporary workspace was removed after verification.

No SPEC-011 provider dispatch, semantic/DAG/state/counter change, or SPEC-012 action occurred during qualification.
