import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";
const loaded = { exports: {} };
vm.runInNewContext(ts.transpileModule(readFileSync(new URL("./commute-time.ts", import.meta.url), "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText, { module: loaded, exports: loaded.exports });
const { singaporeDepartureIso, singaporeInputTime } = loaded.exports;

test("explicit Singapore departure is browser-timezone independent across date boundaries", () => {
  const previous = process.env.TZ;
  try {
    for (const timezone of ["UTC", "America/New_York", "Asia/Singapore"]) {
      process.env.TZ = timezone;
      assert.equal(singaporeDepartureIso("2026-10-20T00:30"), "2026-10-19T16:30:00.000Z");
    }
  } finally { if (previous === undefined) delete process.env.TZ; else process.env.TZ = previous; }
});
test("explicit accepted scenario restores seconds without inventing a new default", () => {
  assert.equal(singaporeInputTime("2026-10-19T16:30:12Z"), "2026-10-20T00:30:12");
  assert.equal(singaporeDepartureIso(singaporeInputTime("2026-10-19T16:30:12Z")), "2026-10-19T16:30:12.000Z");
});
test("missing or invalid departure and timezone-free stored scenarios are rejected", () => {
  for (const value of ["", "08:30", "2026-02-30T08:30", "2026-10-20T25:00"]) assert.throws(() => singaporeDepartureIso(value));
  assert.throws(() => singaporeInputTime("2026-10-20T08:30"));
});
