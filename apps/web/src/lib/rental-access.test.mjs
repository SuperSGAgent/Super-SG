import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

function load(fetch) {
  const loaded = { exports: {} };
  const source = readFileSync(new URL("./rental-access.ts", import.meta.url), "utf8");
  vm.runInNewContext(ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText, {
    module: loaded, exports: loaded.exports, encodeURIComponent,
    require: () => ({ authorizedUserFetch: fetch }),
  });
  return loaded.exports;
}

test("preflight uses authenticated uncached selected-task admission, not global health", async () => {
  const calls = [];
  const api = load(async (...args) => { calls.push(args); return { ok: true, json: async () => ({ available: true }) }; });
  assert.equal((await api.getRentalConversationAccess("owned/task")).available, true);
  assert.equal(calls[0][0], "/api/v1/rental-chat/access?task_id=owned%2Ftask");
  assert.equal(calls[0][1].cache, "no-store");
  await api.getRentalConversationAccess();
  assert.equal(calls[1][0], "/api/v1/rental-chat/access");
});

test("failed admission transport is not available and preserves a retryable input explanation", async () => {
  const api = load(async () => ({ ok: false, status: 503 }));
  await assert.rejects(api.getRentalConversationAccess(), /输入未提交/);
});

test("guest sign-in, quota and account-configuration recovery are distinct", () => {
  const api = load(() => assert.fail("messages must not fetch"));
  assert.match(api.rentalAccessMessage({ available: false, sign_in_required: true }), /登录已获授权的账号/);
  assert.match(api.rentalAccessMessage({ available: false, code: "LLM.RATE_LIMITED" }), /额度/);
  assert.doesNotMatch(api.rentalAccessMessage({ available: false, code: "LLM.NOT_CONFIGURED" }), /先登录/);
  assert.equal(api.rentalAccessMessage({ available: true }), "");
});
