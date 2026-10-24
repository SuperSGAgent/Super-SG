import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import ts from "typescript";
const loaded = { exports: {} };
vm.runInNewContext(ts.transpileModule(readFileSync(new URL("./conversation-progress.ts", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: loaded, exports: loaded.exports, setTimeout, clearTimeout });
const { watchConversationProgress } = loaded.exports;

function payload(stage, status = 200) { return new Response(JSON.stringify({ stage }), { status }); }

test("polls exact task/message, ignores arbitrary labels and stops on committed ready", async () => {
  const stages = [], paths = [], results = ["retrieving", "private reasoning", "checking_travel", "ready"];
  await watchConversationProgress({ taskId: "t/a", messageId: "m?1", signal: new AbortController().signal,
    fetcher: async (path, options) => { paths.push(path); assert.equal(options.cache, "no-store"); return payload(results.shift()); },
    onStage: (stage) => stages.push(stage), pause: async () => {} });
  assert.deepEqual(stages, ["retrieving", "checking_travel", "ready"]);
  assert.equal(paths.length, 4);
  assert.ok(paths.every(p => p.includes("t%2Fa") && p.endsWith("m%3F1")));
});

test("owner/task cancellation suppresses an in-flight old result", async () => {
  const controller = new AbortController(), stages = [];
  let complete;
  const pending = watchConversationProgress({ taskId: "old", messageId: "old", signal: controller.signal,
    fetcher: () => new Promise(resolve => { complete = resolve; }), onStage: s => stages.push(s) });
  controller.abort(); complete(payload("ready")); await pending;
  assert.deepEqual(stages, []);
});

test("progress failures never resend chat and unauthorized read stops", async () => {
  let calls = 0;
  await watchConversationProgress({ taskId: "t", messageId: "m", signal: new AbortController().signal,
    fetcher: async () => { if (++calls === 1) throw new Error("network"); return payload("understanding", 403); },
    onStage: () => assert.fail("must not publish private response"), pause: async () => {} });
  assert.equal(calls, 2);
});
