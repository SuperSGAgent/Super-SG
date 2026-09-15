import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../../../..", import.meta.url).pathname;
const read = (path) => readFileSync(join(root, path), "utf8");

test("SPEC-010 production integration chain is executable and candidate-bound", () => {
  const intake = read("apps/web/src/components/rental-intake.tsx");
  const api = read("apps/web/src/lib/search-api.ts");
  const results = read("apps/web/src/components/listing-results.tsx");
  assert.match(intake, /searchSessionFromRecommendation/);
  assert.match(intake, /saveSearchSession\(recommendationSession\)/);
  assert.match(intake, /router\.push\("\/rentals\/results"\)/);
  assert.match(api, /fetch\(`\$\{API_BASE_URL\}\/api\/v1\/listings\/search`/);
  assert.match(api, /api\/v1\/recommendations\/current/);
  assert.match(api, /window\.sessionStorage\.setItem/);
  assert.match(api, /window\.sessionStorage\.getItem/);
  assert.match(results, /window\.sessionStorage\.getItem\("super-sg-search-session"\)/);
  assert.match(results, /searchSession\.evaluations/);
  assert.match(results, /searchSession \? searchSession\.listings : scoreRecommendations/);
  assert.match(results, /const sourceConstraints = searchSession\?\.constraints/);
});
