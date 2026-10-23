import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../../../..", import.meta.url).pathname;
const intake = readFileSync(join(root, "apps/web/src/components/rental-intake.tsx"), "utf8");

test("chat renders the canonical constraint projection returned by the API", () => {
  assert.match(intake, /setConstraints\(incoming\)/);
  assert.match(intake, /response\.recommendation/);
  assert.doesNotMatch(intake, /mergeConstraints/);
});

test("chat renders verified search media inline before optional results navigation", () => {
  assert.match(intake, /aria-label="聊天推荐房源"/);
  assert.match(intake, /listing\.media\.slice\(0, 2\)/);
  assert.match(intake, /房源图片/);
  assert.match(intake, /核对图片来源/);
  assert.match(intake, /router\.push\("\/rentals\/results"\)/);
  assert.match(intake, /待核实 · 部分条件缺少证据/);
  assert.match(intake, /recommendation\.confirmed_matches/);
});

test("chat delegates progressive search to the authoritative backend", () => {
  assert.match(intake, /getRentalChatReply/);
  assert.match(intake, /searchSessionFromRecommendation/);
  assert.doesNotMatch(intake, /runSearch\(/);
});

test("MRT is not sent to the address filter and empty location results are not silently broadened", () => {
  const api = readFileSync(join(root, "apps/web/src/lib/search-api.ts"), "utf8");
  assert.match(api, /\["area", "school", "workplace"\]/);
  assert.doesNotMatch(api, /\["area", "school", "workplace", "mrt"\]/);
  assert.doesNotMatch(api, /payload = await search\(\[\]\)/);
  assert.match(intake, /不代表已满足目标地点或通勤要求/);
});

test("M03 chat sends one message with a stable id and server revision", () => {
  const api = readFileSync(join(root, "apps/web/src/lib/search-api.ts"), "utf8");
  assert.match(intake, /const clientMessageId = crypto\.randomUUID\(\)/);
  assert.match(intake, /getRentalChatReply\(text, currentTask\.id, clientMessageId, currentTask\.preferenceRevision\)/);
  assert.match(api, /client_message_id: clientMessageId/);
  assert.match(api, /base_preference_revision: basePreferenceRevision/);
  assert.doesNotMatch(api, /current_constraints: currentConstraints/);
});

test("task reload prefers accepted server turns and canonical preferences", () => {
  assert.match(intake, /remote\.conversationMessages\.map/);
  assert.match(intake, /remote\.preferenceConstraints\.map/);
  assert.match(intake, /restoreRemoteTask\(remote\)/);
});

test("distinct amenity fields retain independent identity across mounted snapshot replacements", () => {
  // The API sends cooking, utilities and owner acceptance as different fields
  // with the same display kind. A kind/index key can retain a withdrawn DOM row.
  assert.doesNotMatch(intake, /<div key=\{item\.kind\}/);
  assert.match(intake, /key=\{item\.field \?\? `\$\{item\.kind\}:\$\{item\.label\}`\}/);
});


test("candidate presentation does not upgrade advertisement comparison to verified availability", () => {
  const api = readFileSync(join(root, "apps/web/src/lib/search-api.ts"), "utf8");
  assert.match(api, /资料对照：/);
  assert.doesNotMatch(intake, /主要推荐 · 已核实硬条件/);
});
