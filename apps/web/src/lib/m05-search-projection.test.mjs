import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../../../..", import.meta.url).pathname;
const api = readFileSync(join(root, "apps/web/src/lib/search-api.ts"), "utf8");
const browse = readFileSync(join(root, "apps/web/src/components/browse-listings.tsx"), "utf8");

test("M05 uses the backend rule and score versions as recommendation truth", () => {
  assert.match(api, /rule_set_version: "m05-search-v1"/);
  assert.match(api, /deterministic_score: number/);
  assert.match(api, /recommendationScore: listing\.advisor_group \? undefined : Math\.round\(listing\.deterministic_score\)/);
  assert.doesNotMatch(browse, /scoreRecommendations/);
});

test("M05 maps occupancy and property constraints into database criteria", () => {
  assert.match(api, /minimum_supported_occupants/);
  assert.match(api, /accepted_property_types/);
});

test("M05 does not silently discard an explicit location when no result matches", () => {
  assert.match(api, /const searchWasBroadened = false/);
  assert.doesNotMatch(api, /payload = await search\(\[\]\)/);
});

test("M05 exposes revision-bound pagination instead of truncating the candidate set", () => {
  assert.match(api, /nextCursor: payload\.next_cursor \?\? null/);
  assert.match(api, /export async function loadMoreSearch/);
  assert.match(browse, /载入更多房源/);
});
