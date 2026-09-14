import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("M06 admin UI exposes controlled address and amenity operations", () => {
  const panel = read("../components/admin/admin-listings.tsx");
  assert.match(panel, /Resolve with OneMap/);
  assert.match(panel, /Save geo correction/);
  assert.match(panel, /Recompute amenities/);
  assert.match(panel, /straight-line/);
  assert.match(panel, /Unknown categories/);
  assert.match(panel, /Multiple candidates/);
});

test("M06 client does not accept an arbitrary provider URL", () => {
  const client = read("./enrichment-api.ts");
  assert.match(client, /\/api\/v1\/admin\/enrichment/);
  assert.doesNotMatch(client, /sourceUrl|providerUrl|endpointUrl/);
  assert.match(client, /standardized_address/);
  assert.match(client, /radius_m/);
});
