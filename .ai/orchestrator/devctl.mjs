#!/usr/bin/env node

import { execFileSync } from "node:child_process";
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, readdirSync, renameSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv from "ajv";
import YAML from "yaml";
import { createAdapters } from "./adapters.mjs";
import { runLivePipeline } from "./live-runner.mjs";
import { runLeanPipeline } from "./lean-runner.mjs";
import { normalizeRepoPath, resolveArtifactPath, validateGrokArtifactOperations } from "./policy.mjs";
import { transition } from "./state-machine.mjs";
import { contractManifest, createLeanState, digest } from "./lean-framework.mjs";
import { candidateEvidence, recordCandidateCi, recordCandidateDone, recordCandidateHumanApproval, recordCandidateReadyForMerge, verifyCandidateStatus } from "./lean-evidence.mjs";
import { renderPrDescription } from "./pr-description.mjs";
import { qualificationKey, readQualificationAttestation } from "./throughput.mjs";

export const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const aiRoot = join(repoRoot, ".ai");
const localBin = join(repoRoot, "node_modules", ".bin");
process.env.PATH = `${localBin}:${process.env.PATH ?? ""}`;
const frameworkEnv = join(aiRoot, ".env");
if (existsSync(frameworkEnv)) process.loadEnvFile(frameworkEnv);

function readYaml(path) {
  return YAML.parse(readFileSync(path, "utf8"));
}

function run(command, args = [], options = {}) {
  return execFileSync(command, args, {
    cwd: options.cwd ?? repoRoot,
    encoding: "utf8",
    stdio: options.stdio ?? ["ignore", "pipe", "pipe"],
    timeout: options.timeout ?? 30_000,
    env: process.env,
  }).trim();
}

function tryRun(command, args = [], options = {}) {
  try {
    return { ok: true, output: run(command, args, options) };
  } catch (error) {
    return {
      ok: false,
      output: `${error.stdout ?? ""}${error.stderr ?? ""}`.trim(),
    };
  }
}

function commandExists(command) {
  return tryRun("which", [command]).ok;
}

export function buildWaves(tasks) {
  const byId = new Map(tasks.map((task) => [task.id, task]));
  if (byId.size !== tasks.length) throw new Error("Task IDs must be unique");
  for (const task of tasks) {
    for (const dependency of task.dependencies) {
      if (!byId.has(dependency)) throw new Error(`${task.id} depends on unknown task ${dependency}`);
      if (dependency === task.id) throw new Error(`${task.id} cannot depend on itself`);
    }
  }

  const completed = new Set();
  const waves = [];
  while (completed.size < tasks.length) {
    const ready = tasks.filter(
      (task) => !completed.has(task.id) && task.dependencies.every((dependency) => completed.has(dependency)),
    );
    if (ready.length === 0) throw new Error("Task dependency graph contains a cycle");

    const mutating = ready.filter((task) => task.execution.database_mutating);
    const wave = mutating.length > 0 ? [mutating[0]] : ready.slice(0, 2);
    waves.push(wave);
    wave.forEach((task) => completed.add(task.id));
  }
  return waves;
}

function legacyFeaturePath(featureId) {
  return join(aiRoot, "features", featureId, "tasks.yaml");
}

export function findLeanSpecDir(featureId, root = repoRoot) {
  const specsRoot = join(root, "specs");
  const prefix = featureId.replace("SPEC-", "");
  const match = readdirSync(specsRoot, { withFileTypes: true }).find((entry) => entry.isDirectory() && entry.name.startsWith(`${prefix}-`) && existsSync(join(specsRoot, entry.name, "state.json")));
  if (!match) throw new Error(`No Lean V0.2 directory exists for ${featureId}`);
  return join(specsRoot, match.name);
}

export function loadFeatureDocument(featureId, root = repoRoot) {
  const legacy = join(root, ".ai", "features", featureId, "tasks.yaml");
  if (existsSync(legacy)) return { kind: "legacy", root, directory: dirname(legacy), document: readYaml(legacy), statePath: join(root, ".ai", "state", featureId, "pipeline.json") };
  const directory = findLeanSpecDir(featureId, root);
  return { kind: "lean", root, directory, document: readYaml(join(directory, "tasks.yaml")), statePath: join(directory, "state.json") };
}

export function validateLeanBuildingDocument(loaded) {
  const { document, directory, statePath } = loaded;
  const supportedArtifactVersions = new Set(["0.2.0", "0.3.0"]);
  if (!supportedArtifactVersions.has(document.version)) throw new Error(`Unsupported Lean artifact version: ${document.version}`);
  const state = JSON.parse(readFileSync(statePath, "utf8"));
  if (!supportedArtifactVersions.has(state.version)) throw new Error(`Unsupported Lean artifact version: ${state.version}`);
  if (state.version !== document.version || state.spec_id !== document.feature.id) throw new Error("Lean tasks/state SPEC identity/version mismatch");
  if (!state.contract_freeze || state.gate !== null || !["BUILDING", "REVIEW"].includes(state.lifecycle)) throw new Error("Human Contract Freeze is required before BUILDING DAG execution");
  const frozenManifest = state.contract_freeze.manifest;
  if (state.version === "0.3.0" && (!frozenManifest?.plan_ready || !frozenManifest?.executable_dag_present)) {
    throw new Error("V0.3 state is missing the complete single-freeze contract package");
  }
  if (["spec_hash", "plan_hash", "tasks_hash"].every((key) => frozenManifest?.[key])) {
    const specText = readFileSync(join(loaded.root, document.feature.spec), "utf8");
    const planText = readFileSync(join(loaded.root, document.feature.plan), "utf8");
    const tasksText = readFileSync(join(directory, "tasks.yaml"), "utf8");
    const current = contractManifest(specText, planText, tasksText);
    if (!current.ok || current.semantic_input_digest !== state.contract_freeze.semantic_input_digest || current.semantic_input_digest !== state.semantic_input_digest) {
      throw new Error("Frozen Contract semantic inputs changed; Human Contract re-freeze is required");
    }
  }
  if (state.lifecycle === "REVIEW") {
    const frozen = candidateEvidence(loaded.root, state.spec_id);
    const currentHead = run("git", ["rev-parse", "HEAD"], { cwd: loaded.root });
    if (!frozen || frozen.candidate_sha !== currentHead) throw new Error("REVIEW resume requires current HEAD to equal the immutable final candidate");
  }
  if (document.readiness !== "BUILDING_READY") throw new Error(`${document.feature.id} tasks are not BUILDING_READY`);
  if (!Array.isArray(document.tasks) || document.tasks.length === 0) throw new Error("Frozen Contract requires a non-empty BUILDING DAG");
  const schema = JSON.parse(readFileSync(join(repoRoot, ".ai", "schemas", "tasks.schema.json"), "utf8"));
  validateFeatureDocument(document, schema, document.feature.id);
  const expected = new Set(["codex", "qwen", "grok"]);
  const models = readYaml(join(repoRoot, ".ai", "models.yaml"));
  for (const task of document.tasks) {
    const route = models.role_router[task.role.primary];
    if (!route || !expected.has(route.primary)) throw new Error(`${task.id} has no valid provider route`);
    if (task.role.primary === "reviewer") {
      const expectedReviewer = task.risk === "R3" ? models.role_router.escalation_reviewer?.primary : models.role_router.reviewer?.primary;
      if (route.primary !== expectedReviewer) throw new Error(`${task.id} reviewer route does not match its risk classification`);
    }
  }
  return { state, waves: buildWaves(document.tasks), directory };
}

export function leanResumePlan(loaded) {
  const validated = validateLeanBuildingDocument(loaded);
  const completed = new Set(validated.state.evidence?.integrated_tasks ?? []);
  const next = loaded.document.tasks.filter((task) => !completed.has(task.id) && task.dependencies.every((id) => completed.has(id)));
  if (next.length === 0 && completed.size !== loaded.document.tasks.length) throw new Error("No resumable task; state evidence and DAG disagree");
  return { ...validated, completed: [...completed], next: next.map((task) => task.id) };
}

function leanInit(featureId, slug) {
  if (!/^SPEC-[0-9]{3}$/.test(featureId) || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug ?? "")) throw new Error("lean-init requires SPEC-NNN and a lowercase kebab-case slug");
  const directory = join(repoRoot, "specs", `${featureId.slice(5)}-${slug}`);
  if (existsSync(directory)) throw new Error(`SPEC directory already exists: ${relative(repoRoot, directory)}`);
  mkdirSync(directory, { recursive: false });
  const branch = `feature/${featureId}-${slug}`;
  const files = {
    "spec.md": `# ${featureId} Product Contract\n\n# Objective\n\n# Scope\n\n# Invariants\n\n# Scenarios\n\n# Out of Scope\n`,
    "plan.md": `# ${featureId} Plan\n\nStatus: PLANNING — Human Contract Freeze required.\n`,
    "tasks.yaml": `version: 0.2.0\nreadiness: CONTRACT_REVIEW\nfeature:\n  id: ${featureId}\n  branch: ${branch}\n  spec: specs/${featureId.slice(5)}-${slug}/spec.md\n  plan: specs/${featureId.slice(5)}-${slug}/plan.md\ntasks: []\n`,
    "state.json": `${JSON.stringify(createLeanState(featureId, run("git", ["rev-parse", "HEAD"]), new Date().toISOString(), "0.3.0"), null, 2)}\n`,
    "review.md": `# ${featureId} Human Review\n\nNot generated until REVIEW evidence is complete.\n`,
  };
  for (const [name, content] of Object.entries(files)) writeFileSync(join(directory, name), content);
  console.log(JSON.stringify({ feature: featureId, lifecycle: "PLANNING", gate: "CONTRACT_FREEZE_REQUIRED", files: Object.keys(files).map((name) => relative(repoRoot, join(directory, name))) }, null, 2));
}

function leanContractValidate(featureId) {
  const directory = findLeanSpecDir(featureId);
  const spec = readFileSync(join(directory, "spec.md"), "utf8");
  const plan = readFileSync(join(directory, "plan.md"), "utf8");
  const tasks = readFileSync(join(directory, "tasks.yaml"), "utf8");
  const result = contractManifest(spec, plan, tasks);
  console.log(JSON.stringify({ feature: featureId, ...result }, null, 2));
  if (!result.ok) process.exitCode = 2;
}

export function validateFeatureDocument(document, schema, expectedFeatureId = document.feature?.id) {
  const ajv = new Ajv({ allErrors: true });
  const validate = ajv.compile(schema);
  if (!validate(document)) {
    throw new Error(`Task schema validation failed: ${ajv.errorsText(validate.errors)}`);
  }
  buildWaves(document.tasks);
  if (document.feature.id !== expectedFeatureId) throw new Error(`Feature directory mismatch: expected ${expectedFeatureId}, found ${document.feature.id}`);
  for (const task of document.tasks) {
    if (JSON.stringify(task.feature) !== JSON.stringify(document.feature)) throw new Error(`${task.id} feature contract does not match ${document.feature.id}`);
    for (const artifact of [task.feature.spec, task.feature.plan, ...task.scope.allowed, ...(task.scope.generated ?? []), ...task.scope.forbidden]) {
      normalizeRepoPath(artifact.replace(/\*+.*$/, "placeholder"));
    }
  }
}

function validateAll() {
  const schema = JSON.parse(readFileSync(join(aiRoot, "schemas", "tasks.schema.json"), "utf8"));
  const leanStateSchema = JSON.parse(readFileSync(join(aiRoot, "schemas", "lean-state.schema.json"), "utf8"));
  const models = readYaml(join(aiRoot, "models.yaml"));
  const providers = readYaml(join(aiRoot, "providers.yaml"));
  const config = readYaml(join(aiRoot, "config.yaml"));
  const policy = readYaml(join(aiRoot, "branch-policy.yaml"));
  const environmentContract = readYaml(join(aiRoot, "environment.test.yaml"));
  const frameworkFreeze = JSON.parse(readFileSync(join(aiRoot, "framework-freeze.json"), "utf8"));

  const expected = ["codex", "grok", "qwen"];
  const modelNames = Object.keys(models.models).sort();
  const providerNames = Object.keys(providers.providers).sort();
  if (JSON.stringify(modelNames) !== JSON.stringify(expected)) throw new Error("models.yaml must contain only codex, grok, and qwen");
  if (JSON.stringify(providerNames) !== JSON.stringify(expected)) throw new Error("providers.yaml must contain only codex, grok, and qwen");
  if (config.max_parallel_workers < 2) throw new Error("max_parallel_workers must be at least 2");
  if (config.repair_attempts !== 2) throw new Error("repair_attempts must be 2");
  if (config.provider_call_limits?.codex !== 3) throw new Error("codex provider call limit must be 3");
  if (config.provider_call_limits?.qwen !== 6) throw new Error("qwen provider call limit must be 6");
  if (config.provider_call_limits?.grok !== 4) throw new Error("grok provider call limit must be 4 for one bounded successor re-review");
  if (config.main_merge !== "human_only") throw new Error("main must remain human-only");
  if (config.version !== "0.3.16") throw new Error("Lean Framework baseline must be 0.3.16");
  if (providers.providers.qwen?.max_tool_calls !== 70) throw new Error("Qwen BUILD default max_tool_calls must be 70");
  if (providers.providers.qwen?.max_session_turns !== 30) throw new Error("Qwen BUILD default max_session_turns must be 30");
  if (providers.providers.qwen?.implementation_approval_mode !== "yolo") throw new Error("Qwen BUILD must use non-interactive yolo approval mode");
  const frozenFiles = frameworkFreeze.frozen_files.map((file) => readFileSync(join(repoRoot, file), "utf8"));
  const freezeDigest = digest(frameworkFreeze.frozen_files.map((file, index) => `${file}\0${frozenFiles[index]}`).join(""));
  if (frameworkFreeze.version !== config.version || frameworkFreeze.semantic_digest !== freezeDigest) throw new Error("Framework semantic freeze is stale; re-freeze is required");
  if (JSON.stringify(config.states) !== JSON.stringify(["PLANNING", "BUILDING", "REVIEW", "DONE"])) throw new Error("Lean Framework must expose exactly four lifecycle states");
  if (JSON.stringify(config.human_gates) !== JSON.stringify(["CONTRACT_FREEZE_REQUIRED", "READY_FOR_HUMAN_REVIEW"])) throw new Error("Lean Framework must expose exactly two Human gates");
  if (config.orchestrator !== "codex" || config.default_implementer !== "codex" || config.default_independent_reviewer !== "grok" || config.escalation_reviewer !== "qwen" || config.final_verifier !== "codex") throw new Error("Lean model-role policy must route normal coding/BUILD to Codex, Qwen bounded fallback, Grok review, and Qwen escalation review");
  if (models.role_router.orchestrator?.primary !== "codex" || models.role_router.final_verifier?.primary !== "codex" || models.role_router.backend?.primary !== "codex" || models.role_router.backend?.fallback !== "qwen" || models.role_router.data?.primary !== "codex" || models.role_router.data?.fallback !== "qwen" || models.role_router.frontend?.primary !== "codex" || models.role_router.frontend?.fallback !== "qwen" || models.role_router.reviewer?.primary !== "grok" || models.role_router.escalation_reviewer?.primary !== "qwen") throw new Error("Model routing disagrees with Lean V0.3.16 model-role policy");
  if (config.reviewer_evidence_transport?.mode !== "inline_verified_json" || config.reviewer_evidence_transport?.truncation !== "forbidden" || !Number.isSafeInteger(config.reviewer_evidence_transport?.max_payload_bytes) || config.reviewer_evidence_transport.max_payload_bytes <= 0) throw new Error("Reviewer evidence transport must inline a bounded complete verified package without truncation");
  if (config.reviewer_evidence_transport?.raw_response_persistence !== "immutable_before_parse" || config.reviewer_evidence_transport?.empty_response !== "REVIEW_TRANSPORT_FAILURE" || config.reviewer_evidence_transport?.credentials !== "forbidden") throw new Error("Reviewer raw response persistence must be immutable, pre-parse, and credential-free");
  if (models.role_router.reviewer.primary === models.role_router.backend.primary) throw new Error("Independent reviewer must not be the primary implementer");
  if (environmentContract.version !== "0.2.0" || environmentContract.services?.postgres?.required !== true) throw new Error("Shared runner/CI environment contract is invalid");
  const stateValidator = new Ajv({ allErrors: true }).compile(leanStateSchema);
  if (!stateValidator({ version: "0.2.0", spec_id: "SPEC-999", lifecycle: "PLANNING", gate: "CONTRACT_FREEZE_REQUIRED", current_blocker: null, head_sha: null, semantic_input_digest: null, contract_freeze: null, evidence: {}, provider_calls: [], events: [], merge: null, cleanup: [] })) throw new Error("Lean state schema cannot validate its minimum state");
  if (!policy.pull_request_required || !policy.human_merge_required) throw new Error("main branch human PR gate is required");

  const featuresDir = join(aiRoot, "features");
  for (const name of readdirSync(featuresDir)) {
    const path = join(featuresDir, name, "tasks.yaml");
    if (!existsSync(path)) continue;
    const document = readYaml(path);
    validateFeatureDocument(document, schema, name);
    for (const artifact of [document.feature.spec, document.feature.plan]) {
      if (!existsSync(join(repoRoot, artifact))) throw new Error(`${document.feature.id} references missing artifact ${artifact}`);
    }
    for (const task of document.tasks) {
      const route = models.role_router[task.role.primary];
      if (!route || !expected.includes(route.primary)) throw new Error(`${task.id} has no valid provider route for ${task.role.primary}`);
      if (route.fallback && task.role.primary === "reviewer") throw new Error(`${task.id} reviewer route must not have an implementation fallback`);
      if (route.fallback && !expected.includes(route.fallback)) throw new Error(`${task.id} has an invalid fallback provider`);
    }
  }
  return { modelNames, providerNames, frameworkVersion: config.version };
}

function providerHealth() {
  const config = readYaml(join(aiRoot, "providers.yaml")).providers;
  const adapters = createAdapters(config);
  return Object.fromEntries(Object.entries(adapters).map(([name, adapter]) => [name, adapter.healthcheck()]));
}

function doctor() {
  const checks = [];
  const arch = run("uname", ["-m"]);
  checks.push(["macOS arm64", arch === "arm64", arch]);
  checks.push(["Git", commandExists("git"), tryRun("git", ["--version"]).output]);
  checks.push(["Docker", tryRun("docker", ["info", "--format", "{{.ServerVersion}}"]).ok, tryRun("docker", ["--version"]).output]);
  checks.push(["Repository", existsSync(join(repoRoot, ".git")), repoRoot]);
  const health = providerHealth();
  for (const [name, result] of Object.entries(health)) {
    checks.push([`${name} CLI`, result.cli, result.detail]);
    checks.push([`${name} authentication`, result.authenticated, result.authenticated ? "configured" : "manual action required"]);
  }
  for (const [name, ok, detail] of checks) console.log(`${ok ? "OK" : "BLOCKED"}\t${name}\t${detail}`);
  return checks.every(([, ok]) => ok);
}

function printDryRun(document) {
  const models = readYaml(join(aiRoot, "models.yaml"));
  const waves = buildWaves(document.tasks);
  console.log(`DRY RUN ${document.feature.id}`);
  console.log(`readiness: ${document.readiness}`);
  console.log(`spec: ${document.feature.spec} (parsed)`);
  console.log(`plan: ${document.feature.plan} (parsed)`);
  console.log("No provider will be called. No branch or worktree will be created.");
  waves.forEach((wave, index) => {
    const rendered = wave
      .map((task) => {
        const provider = models.role_router[task.role.primary].primary;
        const worktree = `.ai/worktrees/${document.feature.id}/${task.id.toLowerCase()}-${provider}`;
        return `${task.id}[${provider}/${task.role.primary}] worktree=${worktree}`;
      })
      .join(", ");
    console.log(`wave ${index + 1}: ${rendered}`);
  });
  console.log("CI gate: framework -> backend -> frontend -> security");
  const finalTask = document.tasks.at(-1);
  if (finalTask.execution.mode === "human_gated") console.log("final state: NEEDS_HUMAN_APPROVAL");
}

function printLeanDryRun(loaded, resume = false) {
  const plan = resume ? leanResumePlan(loaded) : validateLeanBuildingDocument(loaded);
  const models = readYaml(join(aiRoot, "models.yaml"));
  console.log(`${resume ? "RESUME" : "DRY RUN"} ${loaded.document.feature.id} (Lean V0.2)`);
  console.log(`lifecycle: ${plan.state.lifecycle}`);
  console.log(`contract: frozen (${plan.state.semantic_input_digest})`);
  console.log("No provider will be called. No branch, commit, or worktree will be created.");
  plan.waves.forEach((wave, index) => console.log(`wave ${index + 1}: ${wave.map((task) => `${task.id}[${models.role_router[task.role.primary].primary}/${task.role.primary}]`).join(", ")}`));
  if (resume) console.log(`next: ${plan.next.join(", ") || "REVIEW transition"}`);
}

function statePath(featureId) {
  return join(aiRoot, "state", featureId, "pipeline.json");
}

function withStateLock(featureId, action) {
  const lock = `${statePath(featureId)}.lock`;
  mkdirSync(dirname(lock), { recursive: true });
  let handle;
  try {
    handle = openSync(lock, "wx");
    return action();
  } finally {
    if (handle !== undefined) closeSync(handle);
    if (existsSync(lock)) unlinkSync(lock);
  }
}

function writeState(featureId, state) {
  const path = statePath(featureId);
  mkdirSync(dirname(path), { recursive: true });
  const temporary = `${path}.${process.pid}.${Date.now()}.tmp`;
  writeFileSync(temporary, `${JSON.stringify(state, null, 2)}\n`, { mode: 0o600 });
  renameSync(temporary, path);
}

function readState(featureId) {
  const path = statePath(featureId);
  if (!existsSync(path)) throw new Error(`No pipeline state exists for ${featureId}`);
  return JSON.parse(readFileSync(path, "utf8"));
}

function ensureCleanRepository() {
  if (run("git", ["status", "--porcelain"])) throw new Error("Repository must be clean before creating feature worktrees");
}

function featureStart(featureId) {
  ensureCleanRepository();
  const document = readYaml(legacyFeaturePath(featureId));
  const branch = document.feature.branch;
  if (!tryRun("git", ["show-ref", "--verify", `refs/heads/${branch}`]).ok) run("git", ["branch", branch, "main"]);
  withStateLock(featureId, () => {
    writeState(featureId, {
      feature: featureId,
      branch,
      state: "PENDING",
      tasks: Object.fromEntries(document.tasks.map((task) => [task.id, "PENDING"])),
      updated_at: new Date().toISOString(),
    });
  });
  console.log(`Feature ready: ${branch}`);
}

function worktreeCheck() {
  const suffix = `${process.pid}-${Date.now()}`;
  const branch = `task/WORKTREE-CHECK-${suffix}`;
  const path = join(aiRoot, "worktrees", `.check-${suffix}`);
  mkdirSync(dirname(path), { recursive: true });
  try {
    run("git", ["worktree", "add", "-b", branch, path, "HEAD"]);
    const inside = run("git", ["rev-parse", "--is-inside-work-tree"], { cwd: path });
    if (inside !== "true") throw new Error("Worktree validation failed");
    console.log(`WORKTREE CHECK PASS: ${relative(repoRoot, path)}`);
  } finally {
    tryRun("git", ["worktree", "remove", "--force", path]);
    tryRun("git", ["branch", "-D", branch]);
    rmSync(path, { recursive: true, force: true });
  }
}

function featureFinish(featureId) {
  withStateLock(featureId, () => {
    const state = readState(featureId);
    state.state = transition(state.state, "NEEDS_HUMAN_APPROVAL");
    state.updated_at = new Date().toISOString();
    writeState(featureId, state);
  });
  console.log(`${featureId}: NEEDS_HUMAN_APPROVAL`);
}

export function validateArchitectReviewOperations(task, operations) {
  const general = validateGrokArtifactOperations(task, operations);
  if (!general.ok) return general;
  const violations = operations.map((operation) => operation.path).filter((path) => !path.startsWith(".ai/artifacts/architecture/"));
  return { ok: violations.length === 0, violations, shell_access: false };
}

function atomicWriteArtifact(path, content) {
  mkdirSync(dirname(path), { recursive: true });
  const temporary = `${path}.${process.pid}.${Date.now()}.tmp`;
  writeFileSync(temporary, content, { mode: 0o600 });
  renameSync(temporary, path);
}

async function architectReview(featureId) {
  validateAll();
  ensureCleanRepository();
  const document = readYaml(legacyFeaturePath(featureId));
  if (run("git", ["branch", "--show-current"]) !== document.feature.branch) throw new Error(`Architect review must run on ${document.feature.branch}`);
  const task = document.tasks.find((candidate) => candidate.id === "ARCH-001");
  if (!task || task.role.primary !== "architect" || task.dependencies.length !== 0) throw new Error("ARCH-001 is not a safe root architect task");
  const models = readYaml(join(aiRoot, "models.yaml"));
  if (models.role_router.architect.primary !== "codex" || models.role_router.architect.fallback !== null) throw new Error("Architect routing must be Codex-only with no fallback");
  const prompt = [
    "You are the Codex Architect for ARCH-001. Review the approved Draft only; do not implement code and do not request shell/tools.",
    "Return exactly one JSON object, without markdown fences, with keys result, summary, contract_decisions, concerns, artifact_operations.",
    "result must be APPROVE, REQUEST_CHANGES, NEEDS_PRODUCT_DECISION, or NEEDS_ARCHITECTURE_DECISION.",
    "artifact_operations must contain exactly one create/update operation for .ai/artifacts/architecture/ARCH-001-review.json.",
    "Its content must itself be a complete JSON review artifact covering entity boundaries, future deduplication, observations/history, null semantics, provenance, constraints/indexes/cascades/enums, migration ownership, and contract freeze readiness.",
    `SPEC:\n${readFileSync(join(repoRoot, document.feature.spec), "utf8")}`,
    `PLAN:\n${readFileSync(join(repoRoot, document.feature.plan), "utf8")}`,
  ].join("\n\n");
  const providers = readYaml(join(aiRoot, "providers.yaml")).providers;
  const result = await createAdapters(providers).codex.run(task, prompt);
  if (!result.ok) throw new Error(`Codex architect review failed: ${result.stderr || "unknown provider error"}`);
  if (result.artifact_operations.length !== 1) throw new Error("ARCH-001 must return exactly one artifact operation");
  const policy = validateArchitectReviewOperations(task, result.artifact_operations);
  if (!policy.ok) throw new Error(`Architect artifact policy violation: ${(policy.violations ?? []).join(", ")}`);
  for (const operation of result.artifact_operations) {
    const artifact = JSON.parse(operation.content);
    if (!artifact || typeof artifact !== "object" || artifact.result !== result.structured_output.result) throw new Error("Architect artifact is invalid or disagrees with the structured result");
  }
  for (const operation of result.artifact_operations) atomicWriteArtifact(resolveArtifactPath(repoRoot, operation.path), `${operation.content.trim()}\n`);
  const changed = [
    ...run("git", ["diff", "--name-only"]).split("\n"),
    ...run("git", ["ls-files", "--others", "--exclude-standard"]).split("\n"),
  ].filter(Boolean);
  if (changed.some((path) => !path.startsWith(".ai/artifacts/architecture/"))) throw new Error(`Architect review changed forbidden paths: ${changed.join(", ")}`);
  console.log(JSON.stringify({ feature: featureId, task: task.id, result: result.structured_output.result, summary: result.structured_output.summary, artifacts: result.artifact_operations.map((operation) => operation.path), next_gate: "HUMAN_ARCHITECT_REVIEW" }, null, 2));
}

function usage() {
  console.log(`Usage: devctl <command> [feature] [args]\n\nCommands:\n  doctor\n  validate\n  worktree-check\n  lean-init FEATURE slug\n  contract-validate FEATURE\n  architect-review FEATURE\n  feature-start FEATURE\n  run FEATURE --dry-run\n  pipeline-status FEATURE\n  pipeline-resume FEATURE [ACTOR AUTHORITY REASON]\n  pr-render framework|spec INPUT_JSON\n  candidate-status FEATURE [PR_HEAD]\n  candidate-ci FEATURE HEAD PASS [CHECK_URL]\n  candidate-approve FEATURE ACTOR AUTHORITY [REVIEW_ID]\n  candidate-ready FEATURE PR_NUMBER\n  candidate-done FEATURE MERGED_HEAD MERGE_SHA PR_NUMBER ACTOR\n  pipeline-stop FEATURE\n  feature-finish FEATURE`);
  console.log("V0.3 additions: candidate-close FEATURE PR_NUMBER; qualification-status");
}

function candidateClose(featureId, prNumber) {
  if (!featureId || !prNumber) throw new Error("candidate-close requires FEATURE and PR_NUMBER");
  const pr = JSON.parse(run("gh", ["pr", "view", String(prNumber), "--json", "state,mergedAt,mergeCommit,headRefOid"], { timeout: 30_000 }));
  if (pr.state !== "MERGED" || !pr.mergeCommit?.oid || !pr.headRefOid) throw new Error("Post-merge closure requires a merged GitHub PR with exact head and merge SHAs");
  const evidence = candidateEvidence(repoRoot, featureId);
  if (!evidence || evidence.candidate_sha !== pr.headRefOid) throw new Error("Merged PR HEAD does not match the immutable candidate");
  run("git", ["fetch", "origin", "main", "--prune"]);
  const closurePath = join(aiRoot, "worktrees", `.closure-${featureId}-${Date.now()}`);
  mkdirSync(dirname(closurePath), { recursive: true });
  run("git", ["worktree", "add", "--detach", closurePath, evidence.candidate_sha]);
  try {
    const originMainContainsMerge = tryRun("git", ["merge-base", "--is-ancestor", pr.mergeCommit.oid, "origin/main"], { cwd: closurePath }).ok;
    if (!originMainContainsMerge) throw new Error("Merge SHA is not reachable from origin/main");
    recordCandidateDone(closurePath, featureId, { merged_head_sha: pr.headRefOid, merge_sha: pr.mergeCommit.oid, originMainContainsMerge, pr: Number(prNumber), actor: "GitHub merge actor" });
  } finally {
    tryRun("git", ["worktree", "remove", "--force", closurePath]);
    rmSync(closurePath, { recursive: true, force: true });
  }
  console.log(`${featureId}: DONE verified automatically for merged PR #${prNumber} without provider calls or additional Human Approval`);
}

function qualificationStatus() {
  const frameworkSha = run("git", ["rev-parse", "HEAD"]);
  const configDigest = digest([
    readFileSync(join(aiRoot, "config.yaml"), "utf8"),
    readFileSync(join(aiRoot, "models.yaml"), "utf8"),
    readFileSync(join(aiRoot, "providers.yaml"), "utf8"),
  ].join("\n"));
  const binding = { frameworkSha, configDigest, validatorVersion: "1" };
  const commonDir = run("git", ["rev-parse", "--git-common-dir"]);
  const path = join(commonDir, "ai-framework-qualification.json");
  console.log(JSON.stringify({ path, key: qualificationKey(binding), ...readQualificationAttestation(path, binding) }, null, 2));
}

async function main() {
  const [command, featureId, ...flags] = process.argv.slice(2);
  switch (command) {
    case "doctor":
      process.exitCode = doctor() ? 0 : 2;
      break;
    case "validate": {
      const result = validateAll();
      console.log(`FRAMEWORK VALID: version=${result.frameworkVersion} models=${result.modelNames.join(",")} providers=${result.providerNames.join(",")}`);
      break;
    }
    case "qualification-status":
      qualificationStatus();
      break;
    case "worktree-check":
      worktreeCheck();
      break;
    case "lean-init":
      leanInit(featureId, flags[0]);
      break;
    case "contract-validate":
      leanContractValidate(featureId);
      break;
    case "architect-review":
      if (!featureId) throw new Error("architect-review requires a feature ID");
      await architectReview(featureId);
      break;
    case "feature-start":
      if (!featureId) throw new Error("feature-start requires a feature ID");
      featureStart(featureId);
      break;
    case "run": {
      if (!featureId) throw new Error("run requires a feature ID");
      const loaded = loadFeatureDocument(featureId);
      const document = loaded.document;
      validateAll();
      if (loaded.kind === "lean" && flags.includes("--dry-run")) printLeanDryRun(loaded);
      else if (loaded.kind === "lean") throw new Error("Lean V0.2 formal dispatch must use pipeline-resume after inspecting its dry-run plan");
      else if (flags.includes("--dry-run")) printDryRun(document);
      else if (document.readiness !== "READY") throw new Error(`${featureId} is ${document.readiness}; formal execution is blocked`);
      else {
        await runLivePipeline({
          repoRoot,
          aiRoot,
          document,
          models: readYaml(join(aiRoot, "models.yaml")),
          providers: readYaml(join(aiRoot, "providers.yaml")),
          config: readYaml(join(aiRoot, "config.yaml")),
        });
      }
      break;
    }
    case "pipeline-status": {
      const loaded = loadFeatureDocument(featureId);
      const state = loaded.kind === "lean" ? JSON.parse(readFileSync(loaded.statePath, "utf8")) : readState(featureId);
      console.log(JSON.stringify(state, null, 2));
      break;
    }
    case "pr-render": {
      if (!featureId || !flags[0]) throw new Error("pr-render requires framework|spec and an input JSON path");
      const input = JSON.parse(readFileSync(resolve(repoRoot, flags[0]), "utf8"));
      console.log(renderPrDescription(featureId, input));
      break;
    }
    case "candidate-status": {
      const head = flags[0] ?? run("git", ["rev-parse", "HEAD"]);
      console.log(JSON.stringify(verifyCandidateStatus(repoRoot, featureId, head), null, 2));
      break;
    }
    case "candidate-ci": {
      recordCandidateCi(repoRoot, featureId, { head_sha: flags[0], result: flags[1], url: flags[2] ?? null });
      console.log(`${featureId}: exact-candidate CI evidence recorded without changing HEAD`);
      break;
    }
    case "candidate-approve": {
      const current_pr_head = run("git", ["rev-parse", "HEAD"]);
      recordCandidateHumanApproval(repoRoot, featureId, { current_pr_head, actor: flags[0], authority: flags[1], review_id: flags[2] ?? null });
      console.log(`${featureId}: Human Approval recorded without changing candidate HEAD`);
      break;
    }
    case "candidate-ready": {
      const current_pr_head = run("git", ["rev-parse", "HEAD"]);
      recordCandidateReadyForMerge(repoRoot, featureId, { current_pr_head, pr: Number(flags[0]) });
      console.log(`${featureId}: READY_FOR_MERGE on immutable candidate ${current_pr_head}`);
      break;
    }
    case "candidate-done": {
      const [merged_head_sha, merge_sha, pr, actor] = flags;
      let originMainContainsMerge = false;
      try { run("git", ["merge-base", "--is-ancestor", merge_sha, "origin/main"]); originMainContainsMerge = true; } catch {}
      recordCandidateDone(repoRoot, featureId, { merged_head_sha, merge_sha, originMainContainsMerge, pr: Number(pr), actor });
      console.log(`${featureId}: DONE verified without mutating the merged candidate`);
      break;
    }
    case "candidate-close":
      candidateClose(featureId, flags[0]);
      break;
    case "pipeline-stop": {
      withStateLock(featureId, () => {
        const state = readState(featureId);
        state.state = transition(state.state, "NEEDS_HUMAN_APPROVAL");
        state.updated_at = new Date().toISOString();
        writeState(featureId, state);
      });
      console.log(`${featureId}: stopped safely`);
      break;
    }
    case "pipeline-resume": {
      const loaded = loadFeatureDocument(featureId);
      if (loaded.kind === "lean") {
        if (flags.length !== 0 && flags.length !== 3) throw new Error("pipeline-resume review retry requires ACTOR AUTHORITY REASON");
        const reviewAuthorization = flags.length === 3
          ? { approved: true, actor: flags[0], authority: flags[1], reason: flags[2] }
          : null;
        validateAll();
        const plan = leanResumePlan(loaded);
        console.log(`RESUME ${featureId} (Lean V0.2): next=${plan.next.join(", ") || "REVIEW transition"}`);
        const result = await runLeanPipeline({
          repoRoot,
          aiRoot,
          loaded,
          plan,
          models: readYaml(join(aiRoot, "models.yaml")),
          providers: readYaml(join(aiRoot, "providers.yaml")),
          config: readYaml(join(aiRoot, "config.yaml")),
          recoverOrphan: true,
          reviewAuthorization,
        });
        console.log(JSON.stringify({ feature: featureId, task: result.task ?? null, provider: result.provider ?? null, result: result.result ?? "REVIEW", lifecycle: result.state.lifecycle }, null, 2));
        break;
      }
      withStateLock(featureId, () => {
        const state = readState(featureId);
        state.state = transition(state.state, "READY");
        state.updated_at = new Date().toISOString();
        writeState(featureId, state);
      });
      const document = loaded.document;
      validateAll();
      await runLivePipeline({
        repoRoot,
        aiRoot,
        document,
        models: readYaml(join(aiRoot, "models.yaml")),
        providers: readYaml(join(aiRoot, "providers.yaml")),
        config: readYaml(join(aiRoot, "config.yaml")),
        resume: true,
      });
      break;
    }
    case "feature-finish":
      featureFinish(featureId);
      break;
    default:
      usage();
      if (command) process.exitCode = 1;
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  main().catch((error) => {
    console.error(`ERROR: ${error.message}`);
    process.exitCode = 1;
  });
}
