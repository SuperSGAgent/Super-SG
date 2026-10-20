# SPEC056 — Actual administrator session boundary

User4118 requires Admin console visible only after administrator login, and requests login with an existing administrator account. The old Web build-token check allows guests to see/use a shared administrator capability. Fix the whole client authorization path, not only the menu.

Supabase remains password/session authority. The backend session profile exposes only capabilities of its verified principal. Explicit trusted top-level scopes remain compatible with service clients; signed server-controlled app_metadata.permissions may assign existing supported admin capabilities to a non-anonymous account. Ignore user_metadata and role names/email/account labels; guests never gain administrator privileges. No new accounts, role grants, password resets or trust-key changes without explicit identified-account authorization.

The Web provider binds server-verified permissions to the exact current access token. Loading, errors, logout and stale/late permission responses fail closed. Admin navigation and all admin page children require that current permission state; direct URLs show a login/access-required boundary. Account menu remains reachable on the administrator shell.

All browser administrator API calls, including staged-media grants, use the current session token at request time. Remove build-time shared credentials from code and rebuilt active environments. API independently enforces exact operation scopes, including ordinary admin vs admin:release separation. Existing signed URLs are not authorization for a new API call.

Acceptance: actual signed backend auth/capability checks and untrusted metadata counterexamples; meaningful token-transition Web tests; guest/normal/privileged isolated browser/API acceptance; full gates/protected merge/main. Privileged fixture proof is not a real administrator password login. If the requested actual admin credential or role is absent, finish the fix and identify that specific login blocker without manufacturing permissions. Original business remains untouched.
