import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";

// Execute the production client with only its authentication/transport boundary replaced.
function client(respond) {
  const calls = [];
  const testModule = { exports: {} };
  const code = ts.transpileModule(readFileSync(new URL("./owner-api.ts", import.meta.url), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  vm.runInNewContext(code, {
    module: testModule, exports: testModule.exports, Error,
    require(name) {
      assert.equal(name, "@/lib/auth-client");
      return { authorizedUserFetch: async (url, init) => {
        calls.push({ url, ...init });
        return respond(calls.length);
      } };
    },
  });
  return { api: testModule.exports, calls };
}

const draft = { address: "18 Example Road", monthly_rent_sgd: "2400", rental_mode: "shared", bedrooms: null, property_type: null };
const result = { listing_id: "listing-1", submission_id: "receipt-1", media_count: 1, status: "active", publication_status: "published", outcome: "created", replayed: false };

test("owner publish sends the same identity and ordered media on a lost-response retry", async () => {
  const { api, calls } = client((attempt) => {
    if (attempt === 1) throw new Error("connection lost after commit");
    return Response.json({ ...result, replayed: true });
  });
  await assert.rejects(api.publishOwnerListing("upload-1", ["b", "a"], draft), /connection lost/);
  const response = await api.publishOwnerListing("upload-1", ["b", "a"], draft);
  assert.equal(response.replayed, true);
  assert.equal(calls[0].body, calls[1].body);
  assert.deepEqual(JSON.parse(calls[1].body), { upload_session_id: "upload-1", media_ids: ["b", "a"], listing: draft });
  assert.equal(calls[1].url, "/api/v1/owner-listings");
});

test("owner publish renders created, historical replay and archived duplicate distinctly", () => {
  const { api } = client(() => Response.json(result));
  assert.match(api.describeOwnerPublication(result), /房源已写入数据库/);
  assert.match(api.describeOwnerPublication({ ...result, replayed: true }), /未重复创建.*不代表当前仍在上架/);
  assert.match(api.describeOwnerPublication({ ...result, outcome: "duplicate", publication_status: "archived" }), /未重复发布.*未重新上架/);
});

test("a replayed duplicate is a historical receipt and does not claim current availability", () => {
  const { api } = client(() => Response.json(result));
  const message = api.describeOwnerPublication({ ...result, outcome: "duplicate", replayed: true, publication_status: "archived" });
  assert.match(message, /之前已确认重复.*已恢复原结果.*不代表当前仍在上架/);
  assert.doesNotMatch(message, /原房源当前未上架/);
});

for (const [status, body, expected] of [
  [409, { detail: { code: "OWNER_INTAKE.IDEMPOTENCY_CONFLICT" } }, /新任务/],
  [422, { error: { details: [{ location: ["body", "listing", "monthly_rent_sgd"], message: "invalid" }] } }, /SGD 月租/],
  [422, { detail: { field_issues: [{ field: "address", code: "invalid" }] } }, /地址/],
  [422, { detail: { code: "MEDIA.IMAGE_REQUIRED" } }, /至少上传一张/],
  [422, { detail: { code: "OWNER_INTAKE.MEDIA_INVALID" } }, /上传会话/],
  [503, { detail: { code: "OWNER_INTAKE.PERSISTENCE_UNAVAILABLE", private: "secret sql" } }, /相同请求不会重复/],
  [401, {}, /登录/],
  [403, {}, /发布权限/],
]) {
  test(`owner publish maps ${status} ${JSON.stringify(body)} to actionable bounded feedback`, async () => {
    const { api } = client(() => Response.json(body, { status }));
    await assert.rejects(api.publishOwnerListing("upload-1", ["photo"], draft), (error) => {
      assert.match(error.message, expected);
      assert.doesNotMatch(error.message, /secret sql/);
      return true;
    });
  });
}

test("non-JSON failures preserve a useful retry message", async () => {
  const { api } = client(() => new Response("upstream broke", { status: 502 }));
  await assert.rejects(api.publishOwnerListing("upload-1", ["photo"], draft), /保留当前任务并重试/);
});

test("owner chat exposes partial unknown facts and server field issues", async () => {
  const { api } = client(() => Response.json({ reply: "请补充月租", ready: false, listing: { ...draft, monthly_rent_sgd: null }, field_issues: [{ field: "monthly_rent_sgd", message: "请补充月租" }] }));
  const response = await api.ownerChat([{ role: "user", content: "我要出租" }], "task-1");
  assert.equal(response.ready, false);
  assert.equal(response.listing.monthly_rent_sgd, null);
  assert.equal(response.field_issues[0].field, "monthly_rent_sgd");
});

for (const [status, code, expected] of [
  ["completed", null, /视觉分析完成/],
  ["skipped_too_large", null, /文件已保存.*超过.*未进行分析/],
  ["unavailable", "not_configured", /文件已保存.*暂不可用/],
  ["failed", "model_unavailable", /文件已保存.*模型暂不可用/],
  ["failed", "authentication_failed", /文件已保存.*授权失败/],
  ["failed", "rate_limited", /文件已保存.*繁忙/],
  ["failed", "timeout", /文件已保存.*超时/],
  ["failed", "provider_unavailable", /文件已保存.*连接失败/],
  ["failed", "invalid_response", /文件已保存.*未返回有效描述/],
  ["failed", "unknown-secret", /文件已保存.*视觉分析失败/],
]) {
  test(`media upload retains ${status}/${code} for honest per-file feedback`, async () => {
    const body = { id: "media-1", media_type: "image", analysis: status === "completed" ? "可见沙发" : null, analysis_status: status, analysis_error_code: code };
    const { api } = client(() => Response.json(body));
    const result = await api.uploadListingMedia({ name: "photo.png", type: "image/png" }, "session-1");
    assert.deepEqual(result, body);
    assert.match(api.describeMediaAnalysis(result), expected);
    assert.doesNotMatch(api.describeMediaAnalysis(result), /unknown-secret|上传失败/);
  });
}

test("legacy and empty analysis are not presented as newly completed", () => {
  const { api } = client(() => Response.json({}));
  assert.equal(api.describeMediaAnalysis({ analysis: null }), "未记录视觉分析结果");
  assert.equal(api.describeMediaAnalysis({ analysis: "旧的有效描述" }), "视觉分析完成");
  assert.doesNotMatch(api.describeMediaAnalysis({ analysis: " ", analysis_status: "completed" }), /分析完成/);
});


test("owner draft preflight distinguishes unknown from conflicting two-person facts", () => {
  const { api } = client(() => Response.json({}));
  assert.equal(api.ownerDraftValidationMessage(null), null);
  assert.equal(api.ownerDraftValidationMessage({ ...draft, two_occupants_allowed: null, two_occupant_rent_sgd: null }), null);
  assert.match(api.ownerDraftValidationMessage({ ...draft, two_occupants_allowed: false, two_occupant_rent_sgd: "2200" }), /不接受两人入住/);
  assert.equal(api.ownerDraftValidationMessage({ ...draft, two_occupants_allowed: true, two_occupant_rent_sgd: "2200" }), null);
});

test("owner draft preflight rejects invalid amount and occupancy before media follow-up", () => {
  const { api } = client(() => Response.json({}));
  for (const price of [0, -1, "NaN", "Infinity"]) assert.match(api.ownerDraftValidationMessage({ ...draft, two_occupant_rent_sgd: price }), /大于 0/);
  for (const count of [0, 1.5, 100]) assert.match(api.ownerDraftValidationMessage({ ...draft, max_occupants: count }), /1 到 99/);
});
