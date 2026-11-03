# Personal local ChatGPT-plan comparison (SPEC059)

This mode is an opt-in local experiment, not a default model, a commercial
subscription relay, or an improvement claim. Normal API billing is separate.
Verify current eligibility with OpenAI before commercial or remote deployment.

## Prerequisites and boundaries

1. Authorize this application independently using the official loopback flow:
   https://developers.openai.com/siwc/token-sharing-open-source/sign-in . Validate
   state, PKCE, ID-token signature/issuer/audience/expiry/nonce and granted scopes.
   Do not borrow another tool's access/refresh tokens. Initial sign-in is currently
   performed outside Super's web UI; no new self-service login button is included.
2. Retain the protected credential record (owner-only regular file, mode 0600):
   `access_token`, `refresh_token`, `id_token`, `scope`, `client_id`, verified
   `subject`, `saved_at` (Unix seconds) and `expires_in`. The adapter serializes
   refresh and atomically replaces rotating credentials. On revocation or failed
   refresh, reconnect explicitly; do not switch billing routes automatically.
3. Use an immutable staged, non-default Agent Release whose model snapshot has
   provider `openai`, official base URL `https://api.openai.com/v1`, a verified
   model ID, `api_key_env=null`, and capabilities `chatgpt_plan=true`,
   `json_object=true`. Do not configure a fallback model or token pricing that
   falsely labels included subscription usage as zero-cost unrestricted usage.
4. Register an owned, active, unpinned **find-home test task**, clearly labelled as
   a test. Preserve ordinary task pins and existing global models. Keep an
   unchanged baseline and the same inventory/context for a meaningful comparison.

## Server-only settings

```text
APP_ENV=local
CHATGPT_PLAN_LOCAL_ENABLED=true
CHATGPT_PLAN_CREDENTIALS_FILE=/private/application/credentials.json
CHATGPT_PLAN_TEST_USER_ID=<application account ID, not ChatGPT email>
CHATGPT_PLAN_TEST_TASK_IDS=<explicit comma-separated test UUIDs>
CHATGPT_PLAN_TEST_RELEASE_ID=<immutable staged release UUID>
```

The adapter uses Responses/SSE with `store=false`, `stream=true`; it sends relevant
history and translates system messages to developer messages. Unsupported sampling
and output-limit parameters are omitted. Client-side text/time limits are enforced,
but **are not a provider-side token/credit reservation**. Configure plan limits in
ChatGPT separately; this integration does not enable or alter credit overage.

No bearer token is stored in provider profiles, exposed in browser environment
variables, or returned by an API. Activation as a legacy/global default is rejected.
All membership inference requires an endpoint authorized by the exact local task
resolver. Shadow/canary/global selection alone cannot grant that authorization.

## Acceptance and diagnosis

- Read the stream through its terminal event. `response.completed` may have empty
  output because text was already sent in deltas; accumulate bounded deltas, then
  require completed status. A delta, HTTP200 or visible catalog is not success.
- Validate structured output with the same application Pydantic contract.
- A transport timeout is not proof that no terminal frame arrived. The safe
  `membership_transport_timeout` log records credentials/response-headers/
  response-stream/stream-close phase, validated-terminal-seen, remaining seconds,
  and timeout kind only; it excludes credentials, paths, exception bodies and
  user/model text. A validated frame followed by a tail timeout is still not an
  accepted stream: retain duplicate-terminal, subsequent-failure and content
  consistency rejection. Do not attach the tentative generation as a usable
  result, release its unknown reservation, retry for free, or expand the budget.
  Old timeouts without this evidence remain stage-unknown; a pure mock cannot
  establish the cause of a historical remote timeout.
- Check persisted `model.completed`, actual model and token usage,
  `model.fallback_applied`, `extraction_status`, task facts and response behavior.
  A correctly generated patch can still be altered by deterministic repair.
- Reproduce multi-turn corrections and entity-role distinctions, not only hello
  world. Preserve failed runs as evidence; do not relabel a fallback as model
  success. Do not claim the entire intelligence redesign is complete.
- Check ordinary account/default task resolution, ownership denial, other origins,
  and no paid fallback. Compare real data coverage before handing over a new URL.
- Disable `CHATGPT_PLAN_LOCAL_ENABLED` to return every test task to normal release
  resolution without deleting history or changing provider/default profiles.

Official transport limitations:
https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations
