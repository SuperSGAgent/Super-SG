# SPEC-028 — Guest access, registration, and durable history

## Goal

Let a visitor use the rental assistant immediately as an isolated Guest, while a
registered user can restore tasks and saved listings across sessions and devices.

## Frozen contract

- Supabase Auth is the sole password/session authority. The application never
  stores or logs passwords, refresh tokens, or verification codes.
- A Guest is a Supabase anonymous authenticated user (`is_anonymous=true`). Guest
  data is tenant-isolated and temporary; it expires after 30 days.
- A registered user is an authenticated Supabase user with
  `is_anonymous=false`. Registered task history and shortlists are durable.
- Public user requests obtain the current Supabase access token at call time.
  The build-time administrator token must never authorize a user request.
- Guests may search and converse, but cannot save a shortlist or publish owner
  listings. The API enforces this independently of the UI.
- Registering the current anonymous identity preserves its subject when Supabase
  supports identity upgrade. Signing into an existing account may explicitly
  claim the current Guest's tasks through a one-time, server-audited transfer.
- A Guest token can only be claimed once, only by a non-anonymous account, and
  cannot be used to claim another permanent account's data.
- Logout removes the permanent browser session and immediately creates a fresh,
  isolated Guest session. Old account history is not visible until login.
- Cross-user reads remain indistinguishable from missing resources.
- Anonymous sign-in is rate limited. Production launch remains blocked until
  CAPTCHA/abuse controls and an email delivery domain are configured.

## Data lifecycle

- `user_tasks.is_guest=true` requires `retention_expires_at`.
- Permanent tasks have `is_guest=false` and no retention expiry.
- Successful Guest claim updates ownership and clears Guest retention in one
  transaction; immutable conversation and recommendation history follows the
  task through existing foreign keys.
- Expired Guest tasks are deleted in bounded batches by the existing background
  worker. Permanent tasks are never selected by this cleanup.
- `guest_account_claims` records the Guest subject, destination account, actor,
  task count, and timestamp. It contains no token or email address.

## Acceptance criteria

1. A fresh browser can use search/chat without a registration form.
2. Guest access cannot read another Guest or permanent user's task.
3. Guest shortlist and owner publication return 403.
4. Register/login/logout work with Supabase sessions and dynamic API tokens.
5. Login to an existing account can claim the current Guest's tasks exactly once.
6. Refresh and a second browser recover permanent history; logout returns to an
   empty Guest workspace.
7. Admin routes continue to require explicit administrator permissions.
8. Chrome desktop and 390 px views have no overflow or console errors.
