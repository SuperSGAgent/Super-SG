import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../../../..", import.meta.url).pathname;
const read = (path) => readFileSync(join(root, path), "utf8");
const results = read("apps/web/src/components/listing-results.tsx");
const mapping = read("apps/web/src/lib/search-api.ts");
const layout = read("apps/web/src/app/layout.tsx");
const backend = read("apps/api/src/api/domain/search.py");

test("GREEN A/B: API-backed Results is isolated from mock/demo controls and copy", () => {
  assert.match(results, /const isApiBacked = searchSession !== null/);
  assert.match(results, /!isApiBacked && demoState === "loading"/);
  assert.match(results, /\{!isApiBacked && <div/);
  assert.match(results, /isApiBacked \? "Search results"/);
  assert.match(results, /isApiBacked \? "Results are sourced/);
});

test("GREEN C/E: normalized backend truth survives session mapping and classification", () => {
  assert.match(backend, /is_active: bool/);
  assert.match(backend, /is_latest_observation: bool/);
  assert.match(mapping, /normalizedListings: BackendListing\[\]/);
  assert.match(mapping, /observationId: listing\.observation_id/);
  assert.match(mapping, /isLatestObservation: listing\.is_latest_observation/);
  assert.match(mapping, /fieldStatuses: listing\.field_statuses/);
  assert.match(mapping, /screening: \{/);
  assert.match(mapping, /const hasMissingFacts = Object\.values\(listing\.field_statuses\)/);
  assert.match(mapping, /overall_hard_outcome === "HARD_FAIL"/);
});

test("GREEN F: frontend TypeScript uses an explicit ReactNode root layout prop", () => {
  assert.match(layout, /import type \{ ReactNode \} from "react"/);
  assert.match(layout, /children: ReactNode/);
  assert.doesNotMatch(layout, /LayoutProps/);
});
