import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("release lifecycle is server gated and client cannot self-qualify", () => {
  const api = read("./admin-llm-api.ts");
  const panel = read("../components/admin/agent-release-control.tsx");
  assert.match(api, /draft.*evaluated.*staged.*active.*retired/);
  assert.doesNotMatch(api, /qualified:\s*true/);
  assert.match(panel, /Run server gate/);
  assert.match(panel, /Create behavior version/);
  assert.match(panel, /Create policy version/);
  assert.match(panel, /Emergency rollback/);
  assert.match(panel, /Start shadow rollout in Governance/);
});

test("governance UI exposes budgets kill switches and privacy-safe evidence", () => {
  const panel = read("../components/admin/admin-governance.tsx");
  const api = read("./admin-governance-api.ts");
  assert.match(panel, /Monthly token budget/);
  assert.match(panel, /Monthly cost budget/);
  assert.match(panel, /Emergency disable/);
  assert.match(panel, /Raw messages and prompts are intentionally excluded/);
  assert.match(panel, /Create read-only rerun/);
  assert.match(api, /monthly_token_budget/);
  assert.match(api, /mode: "read_only"/);
});
