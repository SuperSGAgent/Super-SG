import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

const read = (name) => readFileSync(new URL(name, import.meta.url), "utf8");
const exports = {};
vm.runInNewContext(ts.transpileModule(read("./admin-auth.ts"), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText, { exports });

test("admin permission state cannot survive logout, another identity or token refresh", () => {
  const admin = { access_token: "admin-current", user: { id: "a", is_anonymous: false } };
  const verified = { token: admin.access_token, userId: "a", permissions: ["admin:data"] };
  assert.equal(exports.hasAdminPermission(exports.currentSessionPermissions(admin, verified)), true);
  for (const session of [null, { ...admin, access_token: "new-unverified-token" }, { ...admin, user: { id: "b" } }, { ...admin, user: { id: "a", is_anonymous: true } }]) {
    assert.equal(exports.currentSessionPermissions(session, verified).length, 0);
  }
  assert.equal(exports.hasAdminPermission(["listing:search", "shortlist:write"]), false);
  assert.equal(exports.currentSessionPermissions(admin, null).length, 0);
});

test("all administrator browser clients and media grants use the actual current session", () => {
  for (const name of ["acquisition-api", "admin-workflow-api", "admin-governance-api", "admin-llm-api", "enrichment-api", "media-api", "admin-auth"]) {
    const source = read(`./${name}.ts`);
    assert.doesNotMatch(source, /NEXT_PUBLIC_API_TOKEN|Bearer \$\{API_TOKEN\}/);
    if (name !== "admin-auth") assert.match(source, /authorizedUserFetch/);
  }
  const provider = read("../components/auth-provider.tsx");
  assert.match(provider, /controller\.abort\(\)/);
  assert.match(provider, /profile\.user_id !== session\.user\.id/);
  assert.match(provider, /loading \? \[\] : currentSessionPermissions/);
});
