1. Inspect serving identities, current session auth and all build-token clients; locate existing account credentials without printing secrets.
2. Verified capability profile, signed app_metadata permission boundary, race-safe session permissions; gate all admin UI and migrate clients/media to dynamic tokens.
3. Signed auth/role and token-transition tests, complete suites, actual isolated guest/normal/admin browser/API and logout proof. Remove shared Web credential from independently verified active configs/builds.
4. Protected PR, exact-head CI, main runtime validation. Log in only a real identified admin; report missing credentials/permissions honestly.
