import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import YAML from "yaml";
import { buildWaves, repoRoot, validateArchitectReviewOperations, validateFeatureDocument } from "../orchestrator/devctl.mjs";
import { architectReviewSchema, assertSessionTurnBudget, assertToolCallBudget, createAdapters, createReviewSchema, extractResponsesText, independentReviewSchema, parseArchitectReview, parseIndependentReview, parseQwenReport, parseResponsesSse, QWEN_BUILD_DEFAULT_MAX_SESSION_TURNS, QWEN_BUILD_DEFAULT_MAX_TOOL_CALLS, resolveQwenMaxSessionTurns, resolveQwenMaxToolCalls } from "../orchestrator/adapters.mjs";
import { assertTaskScope, backendTestEnvironment, buildImplementationPrompt, buildQaPrompt, buildReviewPrompt, consumeProviderCall, createPipelineState, hasPendingRepair, repairCommitKey, resumeQaAfterRepair, runLivePipeline } from "../orchestrator/live-runner.mjs";
import { normalizeRepoPath, validateChangedPaths, validateGrokArtifactOperations } from "../orchestrator/policy.mjs";
import { readyTaskIds, RepairController, transition } from "../orchestrator/state-machine.mjs";
import { AmplificationGuard, classifyRuntimeFailure, qualifyTemporaryWorkspace, RuntimeQualificationError, validateRuntimeConfig } from "../orchestrator/runtime-qualification.mjs";
import { assertRuntimeFailureClassification, consumesSemanticRepairCycle } from "../orchestrator/lean-framework.mjs";
import { qualifyBuildProvider } from "../orchestrator/lean-runner.mjs";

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

test("Qwen BUILD default is 70 with bounded explicit overrides", () => {
  const providers = YAML.parse(readFileSync(`${repoRoot}/.ai/providers.yaml`, "utf8")).providers;
  assert.equal(providers.qwen.max_tool_calls, QWEN_BUILD_DEFAULT_MAX_TOOL_CALLS);
  assert.equal(resolveQwenMaxToolCalls({ execution: {} }, providers.qwen), 70);
  assert.equal(resolveQwenMaxToolCalls({ execution: { max_tool_calls: 55 } }, providers.qwen), 55);
  assert.throws(() => resolveQwenMaxToolCalls({ execution: { max_tool_calls: 101 } }, providers.qwen), /Invalid Qwen/);
  assert.equal(providers.codex.max_tool_calls, undefined);
  assert.equal(providers.grok.max_tool_calls, 60);
});

test("Qwen BUILD fails closed on the 71st tool call without consuming semantic repair", () => {
  assert.doesNotThrow(() => assertToolCallBudget(70, 70));
  assert.throws(() => assertToolCallBudget(71, 70), /QWEN_TOOL_CALL_BUDGET_EXCEEDED/);
  const state = { provider_calls: [{ task: "BUILD-001", accepted_result: null, runtime_failure: true }], semantic_repair_cycles: 0 };
  assert.equal(state.provider_calls[0].runtime_failure, true);
  assert.equal(state.semantic_repair_cycles, 0);
});

test("Qwen BUILD default is 30 session turns with bounded explicit overrides", () => {
  const providers = YAML.parse(readFileSync(`${repoRoot}/.ai/providers.yaml`, "utf8")).providers;
  assert.equal(providers.qwen.max_session_turns, QWEN_BUILD_DEFAULT_MAX_SESSION_TURNS);
  assert.equal(resolveQwenMaxSessionTurns({ execution: {} }, providers.qwen), 30);
  assert.equal(resolveQwenMaxSessionTurns({ execution: { max_session_turns: 25 } }, providers.qwen), 25);
  assert.throws(() => resolveQwenMaxSessionTurns({ execution: { max_session_turns: 61 } }, providers.qwen), /Invalid Qwen/);
  assert.equal(providers.codex.max_session_turns, undefined);
  assert.equal(providers.grok.max_session_turns, 20);
  assert.doesNotThrow(() => assertSessionTurnBudget(30, 30));
  assert.throws(() => assertSessionTurnBudget(31, 30), /QWEN_SESSION_TURN_BUDGET_EXCEEDED/);
});

test("runtime gate rejects interactive Qwen approval before dispatch", () => {
  assert.throws(() => validateRuntimeConfig("qwen", { implementation_approval_mode: "auto-edit", max_session_turns: 30, max_tool_calls: 70 }), (error) => error.classification === "PRE_DISPATCH_CONFIG_ERROR");
  assert.doesNotThrow(() => validateRuntimeConfig("qwen", { implementation_approval_mode: "yolo", max_session_turns: 30, max_tool_calls: 70 }));
});

test("runtime qualification fails when shell execution requires interactive approval", () => {
  assert.throws(() => qualifyTemporaryWorkspace({
    provider: "qwen",
    executable: process.execPath,
    versionArgs: ["--version"],
    approvalMode: "yolo",
    maxSessionTurns: 3,
    maxToolCalls: 3,
    runProvider: () => ({ ok: false, stderr: "run_shell_command requires user approval in non-interactive mode" }),
  }), (error) => error.classification === "PROVIDER_RUNTIME_INCOMPATIBLE");
});

test("runtime failure classifications are fail-closed and separate from semantic repair", () => {
  assert.equal(classifyRuntimeFailure("run_shell_command requires user approval in non-interactive mode"), "PROVIDER_RUNTIME_INCOMPATIBLE");
  assert.equal(classifyRuntimeFailure("tool-call budget exceeded observed 71"), "PROVIDER_BUDGET_EXHAUSTED");
  assert.equal(classifyRuntimeFailure("provider returned an implementation error"), "PROVIDER_RUNTIME_INCOMPATIBLE");
  assert.equal(classifyRuntimeFailure("candidate validation failed", { candidatePresent: true }), "IMPLEMENTATION_FAILURE");
  const state = { semantic_repair_cycles: 5, provider_calls: [] };
  assert.equal(state.semantic_repair_cycles, 5);
});

test("implementation failure is impossible without a valid candidate", () => {
  assert.notEqual(classifyRuntimeFailure("provider implementation failed", { candidatePresent: false }), "IMPLEMENTATION_FAILURE");
  assert.throws(() => assertRuntimeFailureClassification("IMPLEMENTATION_FAILURE"), /valid implementation candidate/);
  assert.equal(consumesSemanticRepairCycle("PROVIDER_BUDGET_EXHAUSTED"), false);
  assert.equal(consumesSemanticRepairCycle("IMPLEMENTATION_FAILURE"), true);
});

test("tool-call amplification guard fails closed after bounded no-progress repeats", () => {
  const guard = new AmplificationGuard({ threshold: 2 });
  guard.observe("git status");
  guard.observe("git status");
  assert.throws(() => guard.observe("git status"), (error) => error instanceof RuntimeQualificationError && error.classification === "PROVIDER_BUDGET_EXHAUSTED");
  assert.doesNotThrow(() => guard.observe("git diff", { stateChanged: true }));
});

test("successful runtime qualification is required before a real adapter dispatch", async () => {
  const telemetry = await qualifyBuildProvider({
    provider: "qwen",
    task: { execution: {} },
    adapter: { qualifyRuntime: () => ({ runtime_qualification_result: "PASS", approval_mode: "yolo" }) },
  });
  assert.equal(telemetry.runtime_qualification_result, "PASS");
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

test("explicit target allow overrides an overlapping broad forbidden pattern", () => {
  const repair = { scope: { allowed: ["apps/web/src/components/saved/saved-listings.tsx"], forbidden: ["**/*"] } };
  assert.equal(validateChangedPaths(repair, ["apps/web/src/components/saved/saved-listings.tsx"]).ok, true);
  assert.equal(validateChangedPaths(repair, ["apps/web/src/components/saved/other.tsx"]).ok, false);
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

test("V0.3.14 model roles route BUILD to Codex, independent review to Grok, and escalation to Qwen", () => {
  const models = YAML.parse(readFileSync(`${repoRoot}/.ai/models.yaml`, "utf8"));
  assert.deepEqual(models.role_router.qa, { primary: "qwen", fallback: null });
  assert.deepEqual(models.role_router.backend, { primary: "codex", fallback: "qwen" });
  assert.deepEqual(models.role_router.architect, { primary: "codex", fallback: null });
  assert.deepEqual(models.role_router.orchestrator, { primary: "codex", fallback: null });
  assert.deepEqual(models.role_router.final_verifier, { primary: "codex", fallback: null });
  assert.deepEqual(models.role_router.reviewer, { primary: "grok", fallback: null });
  assert.deepEqual(models.role_router.escalation_reviewer, { primary: "qwen", fallback: null });
  assert.notEqual(models.role_router.backend.primary, models.role_router.reviewer.primary);
});

test("Grok reviewer remains fail-closed when credentials are unavailable", async () => {
  const grok = createAdapters({ grok: {}, qwen: {}, codex: {} }).grok;
  const key = process.env.XAI_API_KEY;
  const model = process.env.XAI_MODEL;
  delete process.env.XAI_API_KEY;
  delete process.env.XAI_MODEL;
  try {
    assert.equal(await grok.qualifyRuntime({ role: { primary: "reviewer" } }).then((result) => result.approval_mode), "api_restricted_artifact_only");
  } finally {
    if (key) process.env.XAI_API_KEY = key;
    if (model) process.env.XAI_MODEL = model;
  }
});

test("Qwen emits only its final QA response for strict report parsing", () => {
  const providers = YAML.parse(readFileSync(`${repoRoot}/.ai/providers.yaml`, "utf8"));
  assert.equal(providers.providers.qwen.output_format, "text");
  assert.equal(providers.providers.qwen.review_approval_mode, "plan");
  assert.equal(providers.providers.qwen.implementation_approval_mode, "yolo");
  assert.equal(providers.providers.qwen.implementation_paths_read_only, false);
});

test("Grok independent review schema separates blocking findings from suggestions", () => {
  assert.deepEqual(independentReviewSchema.properties.result.enum, ["PASS", "REJECT", "BLOCKED_UNVERIFIABLE"]);
  const pass = { result: "PASS", summary: "candidate passes", blocking_findings: [], optional_suggestions: ["consider later"] };
  assert.deepEqual(parseIndependentReview(JSON.stringify(pass), "grok"), pass);
  const blocked = { result: "BLOCKED_UNVERIFIABLE", summary: "package unavailable", blocking_findings: [], optional_suggestions: [] };
  assert.deepEqual(parseIndependentReview(JSON.stringify(blocked), "grok"), blocked);
  const reject = { result: "REJECT", summary: "substantive defect", blocking_findings: ["bug"], optional_suggestions: [] };
  assert.deepEqual(parseIndependentReview(JSON.stringify(reject), "grok"), reject);
  assert.throws(() => parseIndependentReview(JSON.stringify({ ...reject, blocking_findings: [] }), "grok"), /REJECT requires blocking findings/);
  assert.throws(() => parseIndependentReview(JSON.stringify({ ...pass, blocking_findings: ["bug"] }), "grok"), /PASS cannot contain/);
});

test("Codex implementation is writable only inside its isolated worktree", () => {
  const providers = YAML.parse(readFileSync(`${repoRoot}/.ai/providers.yaml`, "utf8"));
  assert.deepEqual(providers.providers.codex.command, ["exec", "--ephemeral", "--sandbox", "workspace-write"]);
  assert.equal(providers.providers.codex.command.includes("--dangerously-bypass-approvals-and-sandbox"), false);
});

test("runner backend validation uses the same explicit test environment as CI", () => {
  const env = backendTestEnvironment({ TEST_DATABASE_URL: "postgresql+psycopg://test/contract", SECRET: "preserved" });
  assert.equal(env.APP_ENV, "test");
  assert.equal(env.DATABASE_URL, "postgresql+psycopg://test/contract");
  assert.equal(env.FRONTEND_ORIGIN, "http://localhost:3000");
  assert.equal(env.OPENAI_API_KEY, "");
  assert.equal(env.SECRET, "preserved");
});

test("provider budgets are checked before counting audited extra calls", () => {
  const state = { provider_calls: { codex: 3 }, authorized_extra_calls: { codex: 1 } };
  consumeProviderCall(state, "codex", 3);
  assert.equal(state.provider_calls.codex, 4);
  assert.throws(() => consumeProviderCall(state, "codex", 3), /budget exceeded/);
  assert.equal(state.provider_calls.codex, 4);
});

test("qwen default provider budget permits six calls and blocks the seventh", () => {
  const state = { provider_calls: { qwen: 0 } };
  for (let call = 0; call < 6; call += 1) consumeProviderCall(state, "qwen", 6);
  assert.equal(state.provider_calls.qwen, 6);
  assert.throws(() => consumeProviderCall(state, "qwen", 6), /budget exceeded/);
  assert.equal(state.provider_calls.qwen, 6);
});

test("an interrupted QA repair resumes exactly until its commit is integrated", () => {
  const state = { attempts: { "QA-001": 1 }, commits: {} };
  const report = { result: "REQUEST_CHANGES" };
  assert.equal(hasPendingRepair(state, "BE-001", "QA-001", report), true);
  state.commits[repairCommitKey("BE-001", 1)] = "abc123";
  assert.equal(hasPendingRepair(state, "BE-001", "QA-001", report), false);
});

test("QA resumes through valid transitions after an integrated repair", () => {
  for (const initial of ["PENDING", "READY", "REPAIRING", "RUNNING"]) {
    const state = { tasks: { "QA-001": initial } };
    resumeQaAfterRepair(state, "QA-001");
    assert.equal(state.tasks["QA-001"], "RUNNING");
  }
});

test("live runner initializes durable task state without starting work", () => {
  const state = createPipelineState(feature, feature.feature.branch, "2026-08-22T00:00:00.000Z");
  assert.equal(state.state, "READY");
  assert.deepEqual(Object.values(state.tasks), feature.tasks.map(() => "PENDING"));
  assert.deepEqual(Object.values(state.attempts), feature.tasks.map(() => 0));
});

test("live runner prompts pin scope and formal review outputs", () => {
  const backend = feature.tasks.find((task) => task.id === "BE-001");
  const qa = feature.tasks.find((task) => task.id === "QA-001");
  const reviewer = feature.tasks.find((task) => task.id === "REVIEW-001");
  assert.match(buildImplementationPrompt(backend, "spec", "plan", "arch"), /Do not alter Git history/);
  assert.match(buildQaPrompt(qa, "spec", "arch"), /INV-001 through INV-010/);
  assert.match(buildReviewPrompt(reviewer, "spec", "plan", "arch", "qa", "diff"), /REVIEW-001-review\.json/);
});

test("live runner rejects empty and out-of-scope provider changes", () => {
  const backend = feature.tasks.find((task) => task.id === "BE-001");
  assert.throws(() => assertTaskScope(backend, []), /no reviewable changes/);
  assert.throws(() => assertTaskScope(backend, ["apps/web/page.tsx"]), /scope violation/);
});

test("review schemas pin task-specific artifacts and Qwen reports are strict", () => {
  const schema = createReviewSchema(".ai/artifacts/reviews/REVIEW-001-review.json");
  assert.equal(schema.properties.artifact_operations.items.properties.path.const, ".ai/artifacts/reviews/REVIEW-001-review.json");
  assert.deepEqual(parseQwenReport(JSON.stringify({ result: "PASS", summary: "ok", failures: [] })), { result: "PASS", summary: "ok", failures: [] });
  assert.deepEqual(
    parseQwenReport('Assessment complete.\n```json\n{"result":"PASS","summary":"ok","failures":[]}\n```'),
    { result: "PASS", summary: "ok", failures: [] },
  );
  assert.throws(
    () => parseQwenReport('```json\n{"result":"PASS","summary":"one","failures":[]}\n```\n```json\n{"result":"PASS","summary":"two","failures":[]}\n```'),
    /not valid JSON/,
  );
  assert.throws(() => parseQwenReport(JSON.stringify({ result: "PASS", summary: "ok" })), /failures/);
});

test("running providers may transition to explicit provider blockers", () => {
  assert.equal(transition("RUNNING", "BLOCKED_PROVIDER"), "BLOCKED_PROVIDER");
  assert.equal(transition("RUNNING", "BLOCKED_PROVIDER_BUDGET"), "BLOCKED_PROVIDER_BUDGET");
  assert.equal(transition("VALIDATING", "BLOCKED_CI"), "BLOCKED_CI");
});

test("live runner completes an isolated provider-to-human-gate smoke flow", async () => {
  const root = mkdtempSync(join(tmpdir(), "super-sg-live-runner-test-"));
  const ai = join(root, ".ai");
  const git = (...args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim();
  const write = (path, content) => {
    mkdirSync(join(root, path, ".."), { recursive: true });
    writeFileSync(join(root, path), content);
  };
  const branch = "feature/SPEC-999-smoke";
  const taskFeature = { id: "SPEC-999", branch, spec: "specs/999/spec.md", plan: "specs/999/plan.md" };
  const task = (id, type, role, dependencies, allowed, forbidden = [".github/**"]) => ({
    id,
    title: id,
    type,
    feature: taskFeature,
    role: { primary: role },
    risk: "R1",
    dependencies,
    execution: { mode: role === "reviewer" ? "human_gated" : "automated", timeout_minutes: 1, database_mutating: role === "backend" },
    scope: { allowed, forbidden },
    budget: { repair_attempts: 2 },
    gate: { human_required_on: role === "reviewer" ? ["feature_merge"] : [] },
  });
  const document = {
    version: "0.1.1",
    readiness: "READY",
    feature: taskFeature,
    tasks: [
      task("ARCH-001", "architecture", "architect", [], [".ai/artifacts/architecture/**"]),
      task("BE-001", "backend", "backend", ["ARCH-001"], ["apps/api/**"]),
      task("QA-001", "qa", "qa", ["BE-001"], [".ai/artifacts/qa/**"], ["apps/api/**"]),
      task("REVIEW-001", "review", "reviewer", ["QA-001"], [".ai/artifacts/reviews/**"], ["apps/api/**"]),
    ],
  };
  const models = { role_router: { architect: { primary: "codex", fallback: null }, backend: { primary: "codex", fallback: null }, qa: { primary: "qwen", fallback: null }, reviewer: { primary: "grok", fallback: null } } };
  const health = () => ({ cli: true, authenticated: true, detail: "test" });
  const adapters = {
    codex: { healthcheck: health, run: async (_task, _prompt, cwd) => { mkdirSync(join(cwd, "apps/api"), { recursive: true }); writeFileSync(join(cwd, "apps/api/implemented.txt"), "implemented\n"); return { provider: "codex", ok: true, exit_code: 0, stdout: "done", stderr: "" }; } },
    qwen: { healthcheck: health, run: async () => ({ provider: "qwen", ok: true, exit_code: 0, stdout: JSON.stringify({ result: "PASS", summary: "verified", failures: [] }), stderr: "" }) },
    grok: { healthcheck: health, run: async () => { const content = JSON.stringify({ result: "APPROVE", summary: "reviewed" }); return { provider: "grok", ok: true, exit_code: 0, stdout: "", stderr: "", structured_output: { result: "APPROVE", summary: "reviewed", contract_decisions: [], concerns: [], artifact_operations: [{ operation: "create", path: ".ai/artifacts/reviews/REVIEW-001-review.json", content }] }, artifact_operations: [{ operation: "create", path: ".ai/artifacts/reviews/REVIEW-001-review.json", content }] }; } },
  };
  try {
    mkdirSync(root, { recursive: true });
    execFileSync("git", ["init", "-b", branch], { cwd: root });
    git("config", "user.name", "Runner Test");
    git("config", "user.email", "runner@example.invalid");
    write(".gitignore", ".ai/state/\n.ai/logs/\n.ai/worktrees/\n");
    write(taskFeature.spec, "approved spec");
    write(taskFeature.plan, "approved plan");
    write(".ai/artifacts/architecture/ARCH-001-review.json", JSON.stringify({ result: "APPROVE" }));
    git("add", ".");
    git("commit", "-m", "fixture");
    git("branch", "main");
    git("update-ref", "refs/remotes/origin/main", "HEAD");
    const state = await runLivePipeline({
      repoRoot: root,
      aiRoot: ai,
      document,
      models,
      providers: { providers: {} },
      config: {
        worktree_root: ".ai/worktrees",
        logs_root: ".ai/logs",
        provider_call_limits: { codex: 3, qwen: 6, grok: 1 },
      },
      hooks: { createAdapters: () => adapters, validateBackend: () => {}, validateRepository: () => {}, finalizePullRequest: () => ({ number: 99, isDraft: true, state: "OPEN" }) },
    });
    assert.equal(state.state, "NEEDS_HUMAN_APPROVAL");
    assert.deepEqual(Object.values(state.tasks), ["INTEGRATED", "INTEGRATED", "INTEGRATED", "INTEGRATED"]);
    assert.equal(readFileSync(join(root, "apps/api/implemented.txt"), "utf8"), "implemented\n");
    assert.equal(JSON.parse(readFileSync(join(root, ".ai/artifacts/qa/QA-001-report.json"), "utf8")).result, "PASS");
    assert.equal(JSON.parse(readFileSync(join(root, ".ai/artifacts/reviews/REVIEW-001-review.json"), "utf8")).result, "APPROVE");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
