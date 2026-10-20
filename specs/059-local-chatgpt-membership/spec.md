# SPEC059 — Personal local ChatGPT-plan model comparison

Rookie authorized continued integration after independent OAuth and one completed
GPT-6.1-Sol request. Preserve the existing default provider and all inventory.
This is not a commercial shared subscription service or the broader advisor-loop
redesign. Reuse httpx, PyJWT, existing immutable release snapshots, task ownership,
and generation/schema validation. No new infrastructure or database schema.

## Contract

- Membership is an explicit boolean `chatgpt_plan` capability on an OpenAI model
  snapshot, not an API key. Credentials are backend-only, independently authorized
  via the official loopback OAuth flow; never borrow another tool's credentials.
- Disabled by default. Permit only local/development/test runtime with an exact
  configured account, task allowlist, and immutable staged release ID. The test
  task must be unpinned; ordinary task pins, models and defaults remain unchanged.
  Server-authorize every selected membership endpoint before generation. An admin
  cannot activate membership as a legacy/global default. No paid fallback.
- Responses HTTP/SSE at the exact official origin: store=false, stream=true,
  include needed context, translate system messages to developer. Omit unsupported
  temperature/max_tokens fields. Accept output only on response.completed with
  completed status; fail on errors, interruption, refusal, incomplete/truncated
  streams or unbounded output. Preserve Pydantic validation and safe diagnostics.
- Read 0600 regular credential records, verify required permission and expiry,
  serialize token refresh across local processes using a file lock; atomically
  replace rotating credentials. Refresh uses the account's own issued client ID,
  official endpoint and fixed resource; do not retry failed refreshes or fallback
  to API billing. No credentials, OAuth response bodies or authorization URLs in
  API responses, audit traces or committed files.
- Preserve provider/global runtime controls, owned-task authorization, workflow
  events and actual model/usage evidence. The local selection's release ID records
  the served immutable snapshot, not the default release. No background shadow
  invocation or opportunistic model calls on ordinary tasks.
- Test ordinary/default/pinned/other-owner denial, local-only authorization,
  strict SSE completion, schema failures, expiry/refresh and no paid fallback.
  Validate a real rental dialogue through the app, not only a hello-world probe.
  Follow final-head CI and protected merge before main delivery. Real data and
  password-session browser acceptance must remain distinguishable from fixtures.

## Official references (verified 2026-10-20)

- https://developers.openai.com/siwc/token-sharing-open-source/sign-in
- https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
- https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations

Quota and account-model access are not unlimited and cannot be inferred from a
catalog. Membership inference is not evidence that the advisor became smarter.

## Live acceptance defect: preserve entity roles during recovery

Real Chrome exposed an existing repair-layer defect: a correct budget-only patch
was marked incomplete because the utterance mentioned unchanged destinations.
Alias matching then promoted the known destination Orchard to a hard residential
area. Scope the repair: a known destination reference alone cannot authorize a
residential constraint; explicit dwelling intent or an outstanding area question
is required. Do not flag an already-confirmed unchanged literal as an omitted
update. Preserve old history, source evidence and genuine new constraints. Also
retain an unqualified budget "以内/以下" as an upper limit rather than a target.
Regress this exact multi-turn case, positive explicit residential changes and
fresh ambiguous references before repeating real Chrome acceptance.
