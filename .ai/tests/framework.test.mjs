import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import YAML from "yaml";
import { buildWaves, repoRoot, validateArchitectReviewOperations, validateFeatureDocument } from "../orchestrator/devctl.mjs";
import { architectReviewSchema, createAdapters, extractResponsesText, parseArchitectReview, parseResponsesSse } from "../orchestrator/adapters.mjs";
import { normalizeRepoPath, validateChangedPaths, validateGrokArtifactOperations } from "../orchestrator/policy.mjs";
import { readyTaskIds, RepairController, transition } from "../orchestrator/state-machine.mjs";

const schema = JSON.parse(readFileSync(`${repoRoot}/.ai/schemas/tasks.schema.json`, "utf8"));
const feature = YAML.parse(readFileSync(`${repoRoot}/.ai/features/SPEC-001/tasks.yaml`, "utf8"));

test("framework dry-run contract validates", () => {
  assert.doesNotThrow(() => validateFeatureDocument(feature, schema));
});

test("scheduler creates the expected provider order", () => {
  const waves = buildWaves(feature.tasks);
  assert.deepEqual(waves.map((wave) => wave.map((task) => task.role.primary)), [["architect"], ["backend"], ["qa"], ["reviewer"]]);
});

test("scheduler rejects dependency cycles", () => {
  const tasks = [
    { id: "A", dependencies: ["B"], execution: { database_mutating: false } },
    { id: "B", dependencies: ["A"], execution: { database_mutating: false } },
  ];
  assert.throws(() => buildWaves(tasks), /cycle/);
});

test("database-mutating tasks are scheduled serially", () => {
  const tasks = [
    { id: "A", dependencies: [], execution: { database_mutating: true } },
    { id: "B", dependencies: [], execution: { database_mutating: true } },
  ];
  assert.deepEqual(buildWaves(tasks).map((wave) => wave.length), [1, 1]);
});

test("provider factory contains exactly the three approved providers", () => {
  const providers = YAML.parse(readFileSync(`${repoRoot}/.ai/providers.yaml`, "utf8")).providers;
  assert.deepEqual(Object.keys(createAdapters(providers)).sort(), ["codex", "grok", "qwen"]);
});

test("dependencies must be integrated before the next task is ready", () => {
  const states = Object.fromEntries(feature.tasks.map((task) => [task.id, "PENDING"]));
  assert.deepEqual(readyTaskIds(feature.tasks, states), ["ARCH-001"]);
  states["ARCH-001"] = "COMPLETED";
  assert.deepEqual(readyTaskIds(feature.tasks, states), []);
  states["ARCH-001"] = "INTEGRATED";
  assert.deepEqual(readyTaskIds(feature.tasks, states), ["BE-001"]);
});

test("state machine rejects invalid transitions", () => {
  assert.equal(transition("PENDING", "READY"), "READY");
  assert.throws(() => transition("PENDING", "DONE"), /Invalid pipeline transition/);
});

test("repair controller blocks after two bounded failures", () => {
  const controller = new RepairController(2);
  const bug = { task_id: "BE-001", summary: "failed", acceptance_failure: "contract" };
  assert.equal(controller.recordFailure(0, bug).state, "REPAIRING");
  assert.equal(controller.recordFailure(1, bug).state, "BLOCKED_REPAIR_LIMIT");
});

test("scope policy rejects implementation edits by QA", () => {
  const qa = feature.tasks.find((task) => task.id === "QA-001");
  assert.equal(validateChangedPaths(qa, ["apps/api/src/api/main.py"]).ok, false);
  assert.equal(validateChangedPaths(qa, [".ai/artifacts/qa/report.json"]).ok, true);
});

test("recursive scope globs allow normalized nested backend paths", () => {
  const backend = feature.tasks.find((task) => task.id === "BE-001");
  assert.equal(validateChangedPaths(backend, ["apps/api/src/api/main.py"]).ok, true);
});

test("scope policy rejects traversal, absolute, backslash, and non-normalized paths", () => {
  for (const path of ["../secret", "/tmp/secret", "apps\\api\\main.py", "apps/api/../web/page.tsx"]) {
    assert.throws(() => normalizeRepoPath(path));
  }
});

test("task feature contracts cannot diverge from their parent feature", () => {
  const invalid = structuredClone(feature);
  invalid.tasks[0].feature = { ...invalid.feature, branch: "feature/SPEC-001-wrong" };
  assert.throws(() => validateFeatureDocument(invalid, schema), /feature contract/);
  assert.throws(() => validateFeatureDocument(feature, schema, "SPEC-999"), /directory mismatch/);
});

test("Grok artifact operations cannot request shell or source changes", () => {
  const arch = feature.tasks.find((task) => task.id === "ARCH-001");
  const archWithArchitectureArtifact = {
    ...arch,
    scope: { ...arch.scope, allowed: [...arch.scope.allowed, ".ai/artifacts/architecture/**"] },
  };
  assert.equal(validateGrokArtifactOperations(arch, [{ operation: "update", path: "docs/adr/001.md", content: "decision" }]).ok, true);
  assert.equal(validateGrokArtifactOperations(arch, [{ operation: "update", path: "apps/api/main.py", content: "source" }]).ok, false);
  assert.equal(validateGrokArtifactOperations(arch, [{ operation: "shell", path: "docs/adr/001.md", content: "rm" }]).ok, false);
  assert.equal(validateArchitectReviewOperations(archWithArchitectureArtifact, [{ operation: "create", path: ".ai/artifacts/architecture/ARCH-001-review.json", content: "{}" }]).ok, true);
  assert.equal(validateArchitectReviewOperations(archWithArchitectureArtifact, [{ operation: "create", path: "docs/adr/001.md", content: "decision" }]).ok, false);
});

test("xAI Responses output is parsed as a strict architect review", () => {
  const review = { result: "APPROVE", summary: "ok", contract_decisions: [], concerns: [], artifact_operations: [] };
  const text = extractResponsesText({ output: [{ content: [{ type: "output_text", text: JSON.stringify(review) }] }] });
  assert.deepEqual(parseArchitectReview(text), review);
  assert.throws(() => parseArchitectReview("not json"), /valid JSON/);
});

test("xAI SSE output text deltas are accumulated and failures are rejected", () => {
  const stream = [
    `event: response.output_text.delta\ndata: {"type":"response.output_text.delta","delta":"{\\"result\\":"}`,
    `event: response.output_text.delta\ndata: {"type":"response.output_text.delta","delta":"\\"APPROVE\\"}"}`,
    "data: [DONE]",
  ].join("\n\n");
  assert.equal(parseResponsesSse(stream), '{"result":"APPROVE"}');
  assert.throws(() => parseResponsesSse('data: {"type":"error","error":{"message":"bad"}}\n\n'), /bad/);
});

test("architect review API schema is strict and pins the only writable artifact", () => {
  assert.equal(architectReviewSchema.additionalProperties, false);
  assert.equal(architectReviewSchema.properties.artifact_operations.maxItems, 1);
  assert.equal(architectReviewSchema.properties.artifact_operations.items.properties.path.const, ".ai/artifacts/architecture/ARCH-001-review.json");
});

test("QA and implementation roles have no cross-provider fallbacks", () => {
  const models = YAML.parse(readFileSync(`${repoRoot}/.ai/models.yaml`, "utf8"));
  assert.deepEqual(models.role_router.qa, { primary: "qwen", fallback: null });
  assert.deepEqual(models.role_router.backend, { primary: "codex", fallback: null });
  assert.deepEqual(models.role_router.architect, { primary: "grok", fallback: null });
});
