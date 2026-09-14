import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";

const root = new URL("../../../..", import.meta.url).pathname;
const read = (path) => readFileSync(join(root, path), "utf8");

test("M07 sends private route requests through the authenticated commute API", () => {
  const api = read("apps/web/src/lib/commute-api.ts");
  assert.match(api, /Authorization: `Bearer \$\{API_TOKEN\}`/);
  assert.match(api, /time_semantics: "depart_at"/);
  assert.match(api, /max_walk_distance_m/);
  assert.match(api, /max_transfers/);
  assert.doesNotMatch(api, /arrive_by: false/);
});

test("M07 results expose bounded batches and per-leg evidence", () => {
  const panel = read("apps/web/src/components/commute-evidence-panel.tsx");
  const results = read("apps/web/src/components/listing-results.tsx");
  assert.match(panel, /const BATCH_SIZE = 5/);
  assert.match(panel, /Calculate next ranked batch/);
  assert.match(panel, /arrival-time routing is not documented/);
  assert.match(results, /Route evidence/);
  assert.match(results, /commuteRoute\.legs\.map/);
});
