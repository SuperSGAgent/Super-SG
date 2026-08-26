import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const api = readFileSync(new URL("./listing-conversation-api.ts", import.meta.url), "utf8");
test("SPEC-013 preserves authenticated conversation transport", () => {
  assert.match(api, /Authorization: `Bearer/);
});
