# Completion evidence

Completed on 2026-09-15.

## Delivered

- Supabase Auth is the only Guest, registration, login, refresh, and logout
  authority. User-facing API clients resolve the current session token for every
  request; the local administrator UAT token is no longer used by user APIs.
- Fresh visitors receive an isolated anonymous Supabase identity and can search
  or converse without a registration form.
- Registered accounts receive durable task history, Saved listings, owner
  intake, and cross-session recovery. Guest Saved and owner-intake endpoints are
  independently denied by the API with 403.
- Guest-to-account migration is transactional, one-time, idempotent for the same
  account, audited without tokens or emails, and guarded against concurrent
  duplicate claims.
- Guest tasks carry a 30-day retention deadline. The existing acquisition worker
  purges expired Guest tasks in bounded, skip-locked batches; permanent tasks are
  excluded.
- Browser caches are scoped to the authenticated subject. Login can preserve a
  claimed Guest workspace; logout clears account state before creating a fresh
  Guest session.
- Operational readiness reports CAPTCHA and production email delivery as launch
  blockers until both are explicitly configured.

## Database and runtime evidence

- Migration round trip: `20260915_0030 -> 20260915_0031 -> 20260915_0030 ->
  20260915_0031`.
- Retention transaction: one expired Guest task deleted, one unexpired Guest task
  preserved, and the rollback restored the baseline of four existing tasks.
- Real local Supabase flow: Guest session 200, task create 201, Guest shortlist
  403, claim 200, old Guest access 404, account history 200, fresh Guest access
  404, and password-login recovery 200.
- Local Supabase Auth enforces anonymous sign-in, an eight-character mixed-case
  and numeric password policy, and manual Guest identity linking.
- UAT cleanup removed the generated registered account and its zero-task claim.
  The application database retained 213 listings, four permanent tasks, zero
  Guest tasks, zero Guest claims, and no active acquisition or workflow runs.

## Browser evidence

- Chrome 153 completed account creation, account Task history, empty Saved,
  logout, fresh Guest Task history, and Guest owner-publication denial.
- At 390 px, viewport and document width were both 390 px.
- Fresh page-error and console-error collections were empty.

## Automated gates

- Backend: 367 tests passed after the final owner-intake authorization and claim
  audit fixes.
- Web: 80 tests passed; ESLint had zero errors and four pre-existing image
  optimization warnings; the Next.js production build passed.
- Framework: 89 tests passed; qualification: 42 tests passed.
- Production dependency audit: zero known vulnerabilities after upgrading
  Next.js and its ESLint configuration to 16.3.5 and moving the shadcn CLI to
  development dependencies.

## Deliberate production blockers

- CAPTCHA/abuse protection is not configured.
- A production email delivery domain and confirmation flow are not configured.
- The static administrator token remains a local Admin UAT convenience and must
  not be supplied to a production web build.
