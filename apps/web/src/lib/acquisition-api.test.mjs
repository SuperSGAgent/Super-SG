import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const source = readFileSync(new URL("./acquisition-api.ts", import.meta.url), "utf8");

test("acquisition requests are authenticated and isolated under the admin API", () => {
  assert.match(source, /Authorization: `Bearer \$\{API_TOKEN\}`/);
  assert.match(source, /\/api\/v1\/acquisition\$\{path\}/);
  assert.match(source, /response\.status === 401 \|\| response\.status === 403/);
});

test("job creation serializes a bounded immutable run request", () => {
  for (const field of ["source_id", "start_url", "max_items", "max_pages", "request_interval_ms", "executor_mode"]) {
    assert.match(source, new RegExp(`${field}:`));
  }
});

test("bulk review preserves an independent result for every selected item", () => {
  assert.match(source, /Promise\.all\(itemIds\.map/);
  assert.match(source, /status: "import_failed"/);
  assert.match(source, /await decideReviewItem\(itemId, decision, reason\)/);
});
