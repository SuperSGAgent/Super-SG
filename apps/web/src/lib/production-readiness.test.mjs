import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("production readiness separates liveness from operational evidence", () => {
  const api = read("admin-governance-api.ts");
  const panel = read("../components/admin/admin-governance.tsx");
  assert.match(api, /\/api\/v1\/admin\/operations\/status/);
  assert.match(panel, /Production readiness/);
  assert.match(panel, /ATTENTION REQUIRED/);
  assert.match(panel, /COMMERCIAL LAUNCH/);
  assert.match(panel, /launchBlockers/);
  assert.match(panel, /acquisitionStale/);
  assert.match(panel, /workflowStale/);
  assert.match(panel, /Backup:/);
});
