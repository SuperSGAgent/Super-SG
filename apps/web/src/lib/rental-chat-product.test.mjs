import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../../../..", import.meta.url).pathname;
const intake = readFileSync(join(root, "apps/web/src/components/rental-intake.tsx"), "utf8");

test("chat treats the API constraint response as the complete current snapshot", () => {
  assert.match(intake, /next = incoming/);
  assert.match(intake, /setConstraints\(next\)/);
  assert.doesNotMatch(intake, /mergeConstraints/);
});

test("chat renders verified search media inline before optional results navigation", () => {
  assert.match(intake, /aria-label="聊天推荐房源"/);
  assert.match(intake, /listing\.media\.slice\(0, 2\)/);
  assert.match(intake, /房源图片/);
  assert.match(intake, /核对图片来源/);
  assert.match(intake, /router\.push\("\/rentals\/results"\)/);
  assert.match(intake, /status !== "rejected"/);
  assert.match(intake, /可能匹配 · 部分资料待核实/);
  assert.match(intake, /\.toSorted\(\(left, right\) => \(right\.media\?\.length \?\? 0\)/);
});

test("chat searches from school and workplace locations, not only an area field", () => {
  assert.match(intake, /\["area", "school", "workplace"\]/);
  assert.doesNotMatch(intake, /kind === "budget"\) \|\| !hasSearchLocation/);
});

test("MRT is not sent to the backend address filter and empty locations broaden honestly", () => {
  const api = readFileSync(join(root, "apps/web/src/lib/search-api.ts"), "utf8");
  assert.match(api, /\["area", "school", "workplace"\]/);
  assert.doesNotMatch(api, /\["area", "school", "workplace", "mrt"\]/);
  assert.match(api, /if \(searchWasBroadened\) payload = await search\(\[\]\)/);
  assert.match(intake, /不代表已满足目标地点或通勤要求/);
});

test("chat sends the prior structured snapshot on every follow-up", () => {
  const api = readFileSync(join(root, "apps/web/src/lib/search-api.ts"), "utf8");
  assert.match(intake, /getRentalChatReply\([\s\S]*constraints, taskRef\.current\?\.id\)/);
  assert.match(api, /current_constraints: currentConstraints/);
  assert.match(api, /task_id: taskId \?\? null/);
});
