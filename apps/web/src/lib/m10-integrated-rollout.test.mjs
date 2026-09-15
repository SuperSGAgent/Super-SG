import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("rollout UI requires explicit task scope and immutable deployment evidence", () => {
  const panel = read("../components/admin/admin-rollouts.tsx");
  const api = read("./admin-llm-api.ts");
  assert.match(panel, /Authorized task IDs/);
  assert.match(panel, /actual Git SHA, database revision and provider/);
  assert.match(panel, /Shadow output is discarded/);
  assert.match(api, /shadow_percent/);
  assert.match(api, /canary_percent/);
});

test("fresh staged releases cannot bypass rollout activation", () => {
  const panel = read("../components/admin/agent-release-control.tsx");
  assert.match(panel, /Start shadow rollout in Governance/);
  assert.match(panel, /Emergency rollback/);
  assert.doesNotMatch(panel, /Activate \/ rollback/);
});
