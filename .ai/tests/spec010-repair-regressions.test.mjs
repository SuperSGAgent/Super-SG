import assert from "node:assert/strict";
import test from "node:test";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../..", import.meta.url).pathname;
const read = (path) => readFileSync(join(root, path), "utf8");
const results = read("apps/web/src/components/listing-results.tsx");
const intake = read("apps/web/src/components/rental-intake.tsx");
const mapping = read("apps/web/src/lib/search-api.ts");
const layout = read("apps/web/src/app/layout.tsx");

test("RED A: API-backed Results still exposes mock/demo copy", () => {
  assert.match(results, /Mock search results|Mock data|Mock warnings/);
});

test("RED B: Results still has a manual demo-state selector", () => {
  assert.match(results, /demoState|demo-state-select/);
});

test("RED C: backend normalized truth is discarded by the session mapping", () => {
  assert.match(mapping, /export type SearchSession = \{ constraints: RentalConstraint\[\]; listings: MockListing\[\]; evaluations: ListingEvaluation\[\] \}/);
  assert.doesNotMatch(mapping, /export type SearchSession = \{[^}]*BackendListing/);
});

test("RED D: intake-to-session-to-results has no executable integration coverage", () => {
  assert.match(intake, /runSearch\(searchConstraints\)/);
  assert.match(intake, /saveSearchSession\(session\)/);
  assert.equal(existsSync(join(root, "apps/web/src/lib/spec010-integration.test.ts")), false);
});

test("RED E: backend screening truth is not covered by a Results mapping test", () => {
  assert.match(mapping, /screening\.decisions/);
  assert.equal(existsSync(join(root, "apps/web/src/lib/spec010-integration.test.ts")), false);
});

test("RED F: frontend TypeScript reproduces the unresolved LayoutProps type", () => {
  assert.match(layout, /LayoutProps/);
  assert.doesNotMatch(layout, /import type \{ LayoutProps \} from "next"/);
});
