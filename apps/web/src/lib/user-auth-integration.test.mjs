import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const root = dirname(fileURLToPath(import.meta.url));
const read = (path) => readFileSync(join(root, path), "utf8");

test("user API clients obtain the current Supabase token instead of the admin build token", () => {
  const auth = read("auth-client.ts");
  assert.match(auth, /signInAnonymously/);
  assert.match(auth, /Authorization.*, `Bearer \$\{token\}`/s);
  for (const file of ["user-task-api.ts", "shortlist-api.ts", "search-api.ts", "commute-api.ts", "owner-api.ts", "workflow-api.ts"]) {
    const source = read(file);
    assert.match(source, /authorizedUserFetch/);
    assert.doesNotMatch(source, /NEXT_PUBLIC_API_TOKEN/);
  }
});

test("account UI exposes Guest, registration, login, logout and history migration", () => {
  const provider = read("../components/auth-provider.tsx");
  const menu = read("../components/account-menu.tsx");
  assert.match(provider, /signInWithPassword/);
  assert.match(provider, /signUp/);
  assert.match(provider, /claimGuestHistory/);
  assert.match(provider, /signOut/);
  assert.match(menu, /Create account/);
  assert.match(menu, /Guest · Sign in/);
});

test("Guest durable-history surfaces are explicitly gated", () => {
  assert.match(read("../components/task-history.tsx"), /Guest conversations are temporary/);
  assert.match(read("../components/saved/saved-listings.tsx"), /Sign in to save listings/);
  assert.match(read("../components/listing-results.tsx"), /auth\.isGuest/);
  assert.match(read("task-cache.ts"), /synchronizeWorkspaceOwner/);
  assert.match(read("../components/auth-provider.tsx"), /Starting secure Guest session/);
  assert.match(read("../components/super-concierge.tsx"), /auth\.isGuest/);
  assert.match(read("../components/owner-listing-intake.tsx"), /Sign in to publish a property/);
});
