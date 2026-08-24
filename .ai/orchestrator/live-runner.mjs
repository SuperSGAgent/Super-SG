import { execFileSync } from "node:child_process";
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import YAML from "yaml";
import { createAdapters, parseQwenReport } from "./adapters.mjs";
import { resolveArtifactPath, validateChangedPaths, validateGrokArtifactOperations } from "./policy.mjs";
import { transition } from "./state-machine.mjs";

function command(commandName, args = [], options = {}) {
  return execFileSync(commandName, args, {
    cwd: options.cwd,
    encoding: "utf8",
    stdio: options.stdio ?? ["ignore", "pipe", "pipe"],
    timeout: options.timeout ?? 30_000,
    env: options.env ?? process.env,
  }).trim();
}

function attempt(commandName, args = [], options = {}) {
  try {
    return { ok: true, exitCode: 0, output: command(commandName, args, options) };
  } catch (error) {
    return { ok: false, exitCode: error.status ?? null, output: `${error.stdout ?? ""}${error.stderr ?? ""}`.trim() };
  }
}

function atomicJson(path, value) {
  mkdirSync(dirname(path), { recursive: true });
  const temporary = `${path}.${process.pid}.${Date.now()}.tmp`;
  writeFileSync(temporary, `${JSON.stringify(value, null, 2)}\n`, { mode: 0o600 });
  renameSync(temporary, path);
}

export function collectWorkingChanges(worktree) {
  return [
    ...command("git", ["diff", "--name-only"], { cwd: worktree }).split("\n"),
    ...command("git", ["ls-files", "--others", "--exclude-standard"], { cwd: worktree }).split("\n"),
  ].filter(Boolean).sort();
}

export function assertTaskScope(task, changedPaths) {
  const policy = validateChangedPaths(task, changedPaths);
  if (!policy.ok) throw new Error(`${task.id} scope violation: ${policy.violations.join(", ")}`);
  if (changedPaths.length === 0) throw new Error(`${task.id} produced no reviewable changes`);
  return changedPaths;
}

export function createPipelineState(document, branch, now = new Date().toISOString()) {
  return {
    feature: document.feature.id,
    branch,
    state: "READY",
    tasks: Object.fromEntries(document.tasks.map((task) => [task.id, "PENDING"])),
    attempts: Object.fromEntries(document.tasks.map((task) => [task.id, 0])),
    commits: {},
    provider_calls: { codex: 0, qwen: 0, grok: 0 },
    started_at: now,
    updated_at: now,
  };
}

export function consumeProviderCall(state, provider, baseLimit) {
  const extra = state.authorized_extra_calls?.[provider] ?? 0;
  if (!Number.isInteger(extra) || extra < 0) throw new Error(`Invalid authorized extra-call count for ${provider}`);
  const limit = baseLimit + extra;
  if (state.provider_calls[provider] >= limit) {
    throw Object.assign(new Error(`${provider} call budget exceeded`), { pipelineState: "BLOCKED_PROVIDER_BUDGET" });
  }
  state.provider_calls[provider] += 1;
}

export function repairCommitKey(backendId, qaAttempt) {
  return `${backendId}-repair-${qaAttempt}`;
}

export function hasPendingRepair(state, backendId, qaId, qaReport) {
  const attempt = state.attempts[qaId];
  return qaReport?.result === "REQUEST_CHANGES" && attempt > 0 && !state.commits[repairCommitKey(backendId, attempt)];
}

export function buildImplementationPrompt(task, spec, plan, architect, repairReport = null) {
  return [
    `Execute ${task.id}: ${task.title} inside the provided isolated Git worktree.`,
    "Implement only the frozen SPEC-001 contract. Do not alter Git history, commit, push, merge, or edit files outside task scope.",
    `Allowed: ${[...task.scope.allowed, ...(task.scope.generated ?? [])].join(", ")}`,
    `Forbidden: ${task.scope.forbidden.join(", ")}`,
    "Run relevant backend tests. Do not implement scraping, UI, broad CRUD, entity-resolution algorithms, or any deferred feature.",
    repairReport ? `Repair report:\n${JSON.stringify(repairReport, null, 2)}` : "",
    `SPEC:\n${spec}`,
    `PLAN:\n${plan}`,
    `FROZEN ARCHITECT CONTRACT:\n${architect}`,
  ].filter(Boolean).join("\n\n");
}

export function buildQaPrompt(task, spec, architect) {
  return [
    `Independently evaluate ${task.id}: ${task.title}. You are read-only and must not edit files or run shell commands.`,
    "Inspect the repository and derive expectations from the approved SPEC and frozen Architect contract.",
    "Return JSON only with keys result, summary, failures. result must be PASS, REQUEST_CHANGES, NEEDS_PRODUCT_DECISION, or NEEDS_ARCHITECTURE_DECISION. failures must be an array of objects with summary and acceptance_failure.",
    "Verify INV-001 through INV-010 and Scenarios A through H, migration ownership/safety, null semantics, provenance, history immutability, and transactionally consistent Listing cache behavior.",
    `SPEC:\n${spec}`,
    `FROZEN ARCHITECT CONTRACT:\n${architect}`,
  ].join("\n\n");
}

export function buildReviewPrompt(task, spec, plan, architect, qa, diff) {
  const artifactPath = `.ai/artifacts/reviews/${task.id}-review.json`;
  return [
    `Perform ${task.id}: ${task.title} as an independent Grok reviewer. Do not request shell access and do not implement code.`,
    "Return exactly one JSON object with result, summary, contract_decisions, concerns, artifact_operations.",
    "result must be APPROVE, REQUEST_CHANGES, NEEDS_PRODUCT_DECISION, or NEEDS_ARCHITECTURE_DECISION.",
    `artifact_operations must contain exactly one create/update operation for ${artifactPath}. Its content must be a complete JSON review report.`,
    "Check architecture fidelity, INV-001 through INV-010, Scenarios A through H, scope, migration safety, provenance, null semantics, history protection, test evidence, and QA findings.",
    `SPEC:\n${spec}`,
    `PLAN:\n${plan}`,
    `ARCHITECT CONTRACT:\n${architect}`,
    `QA REPORT:\n${qa}`,
    `FEATURE DIFF AGAINST MAIN:\n${diff}`,
  ].join("\n\n");
}

function createWorktree(repoRoot, worktreeRoot, document, task, provider, attemptNumber) {
  const suffix = attemptNumber > 0 ? `-repair-${attemptNumber}` : "";
  const branch = `task/${document.feature.id}-${task.id}-${provider}${suffix}`;
  const path = join(worktreeRoot, document.feature.id, `${task.id.toLowerCase()}-${provider}${suffix}`);
  if (existsSync(path)) throw new Error(`Task worktree already exists: ${relative(repoRoot, path)}`);
  if (attempt("git", ["show-ref", "--verify", `refs/heads/${branch}`], { cwd: repoRoot }).ok) {
    throw new Error(`Task branch already exists: ${branch}`);
  }
  mkdirSync(dirname(path), { recursive: true });
  command("git", ["worktree", "add", "-b", branch, path, document.feature.branch], { cwd: repoRoot, timeout: 60_000 });
  return { branch, path };
}

function removeWorktree(repoRoot, worktree) {
  const removed = attempt("git", ["worktree", "remove", "--force", worktree.path], { cwd: repoRoot, timeout: 60_000 });
  if (!removed.ok) throw new Error(`Could not remove task worktree ${worktree.path}: ${removed.output}`);
  const deleted = attempt("git", ["branch", "-D", worktree.branch], { cwd: repoRoot });
  if (!deleted.ok) throw new Error(`Could not remove task branch ${worktree.branch}: ${deleted.output}`);
}

function commitWorktree(task, worktree, message) {
  const changes = assertTaskScope(task, collectWorkingChanges(worktree.path));
  command("git", ["add", "--", ...changes], { cwd: worktree.path });
  command("git", ["commit", "-m", message], { cwd: worktree.path, timeout: 60_000 });
  return command("git", ["rev-parse", "HEAD"], { cwd: worktree.path });
}

function integrateCommit(repoRoot, commit) {
  const result = attempt("git", ["cherry-pick", commit], { cwd: repoRoot, timeout: 120_000 });
  if (!result.ok) {
    attempt("git", ["cherry-pick", "--abort"], { cwd: repoRoot });
    throw new Error(`Integration conflict for ${commit}: ${result.output}`);
  }
  return command("git", ["rev-parse", "HEAD"], { cwd: repoRoot });
}

function writeProviderLog(logRoot, task, attemptNumber, result) {
  const path = join(logRoot, `${task.id}-attempt-${attemptNumber}.json`);
  atomicJson(path, {
    task_id: task.id,
    provider: result.provider,
    ok: result.ok,
    exit_code: result.exit_code,
    stdout: result.stdout,
    stderr: result.stderr,
    recorded_at: new Date().toISOString(),
  });
}

export function backendTestEnvironment(environment = process.env) {
  return {
    ...environment,
    APP_ENV: "test",
    DATABASE_URL: environment.TEST_DATABASE_URL ?? "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/postgres",
    FRONTEND_ORIGIN: "http://localhost:3000",
    OPENAI_API_KEY: "",
  };
}

function validateBackend(worktree) {
  const api = join(worktree, "apps", "api");
  const env = backendTestEnvironment();
  command("uv", ["sync", "--locked"], { cwd: api, timeout: 300_000 });
  command("uv", ["run", "ruff", "check", "."], { cwd: api, timeout: 120_000, env });
  command("uv", ["run", "pytest"], { cwd: api, timeout: 600_000, env });
}

function validateRepository(repoRoot) {
  command("npm", ["run", "framework:validate"], { cwd: repoRoot, timeout: 120_000 });
  command("npm", ["run", "framework:test"], { cwd: repoRoot, timeout: 120_000 });
  validateBackend(repoRoot);
  const web = join(repoRoot, "apps", "web");
  command("npm", ["ci"], { cwd: web, timeout: 300_000 });
  command("npm", ["run", "lint"], { cwd: web, timeout: 300_000 });
  command("npm", ["run", "build"], { cwd: web, timeout: 600_000 });
  const trackedEnv = command("git", ["ls-files"], { cwd: repoRoot }).split("\n").filter((path) => /(^|\/)\.env($|\.)/.test(path) && !/(^|\/)\.env\.example$/.test(path));
  if (trackedEnv.length) throw new Error(`Tracked local environment files: ${trackedEnv.join(", ")}`);
  const secretPattern = [
    "github" + "_pat_",
    "gh" + "o_[A-Za-z0-9]{20,}",
    "s" + "k-[A-Za-z0-9]{20,}",
    "XAI_API" + "_KEY=[^[:space:]]+",
    "DASHSCOPE_API" + "_KEY=[^[:space:]]+",
  ].join("|");
  const secrets = attempt("git", ["grep", "-nE", `(${secretPattern})`, "--", ":!package-lock.json", ":!.github/workflows/ci.yml"], { cwd: repoRoot });
  if (secrets.ok && secrets.output) throw new Error(`Possible committed secret detected:\n${secrets.output}`);
  if (!secrets.ok && secrets.exitCode !== 1) throw new Error(`Secret scan failed: ${secrets.output}`);
}

function finalizePullRequest(repoRoot, branch) {
  command("git", ["push", "origin", branch], { cwd: repoRoot, timeout: 120_000 });
  const pr = JSON.parse(command("gh", ["pr", "view", "--json", "number,isDraft,state"], { cwd: repoRoot }));
  if (!pr.isDraft || pr.state !== "OPEN") throw new Error("Feature PR must remain OPEN and Draft at the Human gate");
  try {
    command("gh", ["pr", "checks", String(pr.number), "--watch", "--interval", "10"], { cwd: repoRoot, timeout: 900_000 });
  } catch (error) {
    throw Object.assign(new Error(`GitHub CI failed: ${error.stdout ?? ""}${error.stderr ?? ""}`), { pipelineState: "BLOCKED_CI" });
  }
  return pr;
}

function advanceTask(state, taskId, next) {
  state.tasks[taskId] = transition(state.tasks[taskId], next);
  state.updated_at = new Date().toISOString();
}

export function resumeQaAfterRepair(state, qaId) {
  if (state.tasks[qaId] === "PENDING") advanceTask(state, qaId, "READY");
  if (state.tasks[qaId] === "READY" || state.tasks[qaId] === "REPAIRING") advanceTask(state, qaId, "RUNNING");
  if (state.tasks[qaId] !== "RUNNING") throw new Error(`Cannot resume ${qaId} after repair from ${state.tasks[qaId]}`);
}

function blockPipeline(state, next, statePath, error) {
  state.state = next;
  state.error = error.message;
  state.updated_at = new Date().toISOString();
  atomicJson(statePath, state);
}

function requireHealthyProviders(adapters, document, models) {
  const needed = new Set(document.tasks.map((task) => task.role.primary));
  for (const role of needed) {
    const route = models.role_router[role];
    if (!route) throw new Error(`Role ${role} has no provider route`);
    const candidates = [route.primary, route.fallback].filter(Boolean);
    if (role === "reviewer" || role === "architect" || role === "escalation_reviewer") candidates.splice(1);
    if (!candidates.some((provider) => { const health = adapters[provider].healthcheck(); return health.cli && health.authenticated; })) {
      throw new Error(`${role} provider route is unavailable: ${candidates.join(", ")}`);
    }
  }
}

function selectImplementationProvider(adapters, task, models) {
  const route = models.role_router[task.role.primary];
  for (const provider of [route?.primary, route?.fallback].filter(Boolean)) {
    const health = adapters[provider].healthcheck();
    if (health.cli && health.authenticated) return provider;
  }
  throw new Error(`${task.id} has no healthy implementation provider`);
}

function clearInterruptedTaskWorktrees(repoRoot, worktreeRoot, document, state, models) {
  for (const task of document.tasks) {
    if (["INTEGRATED", "DONE"].includes(state.tasks[task.id])) continue;
    const provider = models.role_router[task.role.primary].primary;
    for (let attemptNumber = 0; attemptNumber <= (state.attempts[task.id] ?? 0); attemptNumber += 1) {
      const suffix = attemptNumber > 0 ? `-repair-${attemptNumber}` : "";
      const path = join(worktreeRoot, document.feature.id, `${task.id.toLowerCase()}-${provider}${suffix}`);
      const branch = `task/${document.feature.id}-${task.id}-${provider}${suffix}`;
      if (existsSync(path)) {
        const removed = attempt("git", ["worktree", "remove", "--force", path], { cwd: repoRoot, timeout: 60_000 });
        if (!removed.ok) throw new Error(`Cannot clean interrupted worktree ${path}: ${removed.output}`);
      }
      if (attempt("git", ["show-ref", "--verify", `refs/heads/${branch}`], { cwd: repoRoot }).ok) {
        const deleted = attempt("git", ["branch", "-D", branch], { cwd: repoRoot });
        if (!deleted.ok) throw new Error(`Cannot clean interrupted branch ${branch}: ${deleted.output}`);
      }
    }
    state.tasks[task.id] = "PENDING";
  }
}

export async function runLivePipeline({ repoRoot, aiRoot, document, models, providers, config, resume = false, hooks = {} }) {
  const branch = command("git", ["branch", "--show-current"], { cwd: repoRoot });
  if (branch !== document.feature.branch) throw new Error(`Live pipeline must run on ${document.feature.branch}`);
  if (command("git", ["status", "--porcelain"], { cwd: repoRoot })) throw new Error("Repository must be clean before live execution");

  const adapters = (hooks.createAdapters ?? createAdapters)(providers.providers);
  requireHealthyProviders(adapters, document, models);
  const statePath = join(aiRoot, "state", document.feature.id, "pipeline.json");
  const lockPath = `${statePath}.runner.lock`;
  mkdirSync(dirname(lockPath), { recursive: true });
  let lock;
  try {
    lock = openSync(lockPath, "wx");
  } catch {
    throw new Error(`Another live runner is active for ${document.feature.id}`);
  }

  const worktreeRoot = join(repoRoot, config.worktree_root);
  const logRoot = join(repoRoot, config.logs_root, document.feature.id);
  let state;
  if (existsSync(statePath)) {
    if (!resume) throw new Error(`Pipeline state already exists for ${document.feature.id}; use pipeline-resume after inspecting it`);
    state = JSON.parse(readFileSync(statePath, "utf8"));
    if (state.feature !== document.feature.id || state.branch !== branch || state.state !== "READY") throw new Error("Pipeline state is not eligible for resume");
    clearInterruptedTaskWorktrees(repoRoot, worktreeRoot, document, state, models);
  } else {
    if (resume) throw new Error(`No pipeline state exists for ${document.feature.id}`);
    state = createPipelineState(document, branch);
  }
  atomicJson(statePath, state);
  try {
    state.state = transition(state.state, "RUNNING");
    atomicJson(statePath, state);
    const spec = readFileSync(join(repoRoot, document.feature.spec), "utf8");
    const plan = readFileSync(join(repoRoot, document.feature.plan), "utf8");
    const architectPath = join(aiRoot, "artifacts", "architecture", "ARCH-001-review.json");
    const architect = readFileSync(architectPath, "utf8");
    if (JSON.parse(architect).result !== "APPROVE") throw new Error("Frozen Architect artifact is not APPROVE");

    const archTask = document.tasks.find((task) => task.id === "ARCH-001");
    if (state.tasks[archTask.id] !== "INTEGRATED") {
      for (const next of ["READY", "RUNNING", "VALIDATING", "COMPLETED", "INTEGRATED"]) advanceTask(state, archTask.id, next);
      state.commits[archTask.id] = command("git", ["rev-parse", "HEAD"], { cwd: repoRoot });
      atomicJson(statePath, state);
    }

    const backend = document.tasks.find((task) => task.role.primary === "backend");
    const runBackend = async (repairReport = null) => {
      const attemptNumber = state.attempts[backend.id];
      const implementationProvider = selectImplementationProvider(adapters, backend, models);
      const worktree = createWorktree(repoRoot, worktreeRoot, document, backend, implementationProvider, attemptNumber);
      try {
        const before = command("git", ["rev-parse", "HEAD"], { cwd: worktree.path });
        consumeProviderCall(state, implementationProvider, config.provider_call_limits[implementationProvider]);
        atomicJson(statePath, state);
        const result = await adapters[implementationProvider].run(backend, buildImplementationPrompt(backend, spec, plan, architect, repairReport), worktree.path);
        writeProviderLog(logRoot, backend, attemptNumber, result);
        if (!result.ok) throw Object.assign(new Error(`${implementationProvider} provider failed: ${result.stderr || result.stdout}`), { pipelineState: "BLOCKED_PROVIDER" });
        if (command("git", ["rev-parse", "HEAD"], { cwd: worktree.path }) !== before) throw new Error(`${implementationProvider} must not create commits; runner owns integration history`);
        assertTaskScope(backend, collectWorkingChanges(worktree.path));
        (hooks.validateBackend ?? validateBackend)(worktree.path);
        const commit = commitWorktree(backend, worktree, repairReport ? `fix: repair ${document.feature.id} acceptance failures` : `feat: implement ${document.feature.id} domain foundation`);
        return integrateCommit(repoRoot, commit);
      } finally {
        removeWorktree(repoRoot, worktree);
      }
    };

    if (state.tasks[backend.id] !== "INTEGRATED") {
      advanceTask(state, backend.id, "READY");
      advanceTask(state, backend.id, "RUNNING");
      const backendCommit = await runBackend();
      advanceTask(state, backend.id, "VALIDATING");
      advanceTask(state, backend.id, "COMPLETED");
      advanceTask(state, backend.id, "INTEGRATED");
      state.commits[backend.id] = backendCommit;
      atomicJson(statePath, state);
    }

    const qa = document.tasks.find((task) => task.role.primary === "qa");
    let qaReport = existsSync(join(aiRoot, "artifacts", "qa", `${qa.id}-report.json`))
      ? JSON.parse(readFileSync(join(aiRoot, "artifacts", "qa", `${qa.id}-report.json`), "utf8"))
      : null;
    if (state.tasks[qa.id] !== "INTEGRATED") {
      if (hasPendingRepair(state, backend.id, qa.id, qaReport)) {
        const repairKey = repairCommitKey(backend.id, state.attempts[qa.id]);
        state.commits[repairKey] = await runBackend(qaReport);
        resumeQaAfterRepair(state, qa.id);
        atomicJson(statePath, state);
      }
      advanceTask(state, qa.id, "READY");
      resumeQaAfterRepair(state, qa.id);
      while (true) {
      const attemptNumber = state.attempts[qa.id];
      const worktree = createWorktree(repoRoot, worktreeRoot, document, qa, "qwen", attemptNumber);
      try {
        consumeProviderCall(state, "qwen", config.provider_call_limits.qwen);
        atomicJson(statePath, state);
        const result = await adapters.qwen.run(qa, buildQaPrompt(qa, spec, architect), worktree.path);
        writeProviderLog(logRoot, qa, attemptNumber, result);
        if (!result.ok) throw Object.assign(new Error(`Qwen provider failed: ${result.stderr || result.stdout}`), { pipelineState: "BLOCKED_PROVIDER" });
        qaReport = parseQwenReport(result.stdout);
        const reportPath = `.ai/artifacts/qa/${qa.id}-report.json`;
        atomicJson(resolveArtifactPath(worktree.path, reportPath), { ...qaReport, task_id: qa.id, attempt: attemptNumber, provider: "qwen" });
        const commit = commitWorktree(qa, worktree, `test: record ${document.feature.id} QA attempt ${attemptNumber + 1}`);
        state.commits[`${qa.id}-attempt-${attemptNumber}`] = integrateCommit(repoRoot, commit);
      } finally {
        removeWorktree(repoRoot, worktree);
      }
      if (qaReport.result === "PASS") break;
      if (qaReport.result === "NEEDS_PRODUCT_DECISION") throw Object.assign(new Error(qaReport.summary), { pipelineState: "NEEDS_PRODUCT_DECISION" });
      if (qaReport.result === "NEEDS_ARCHITECTURE_DECISION") throw Object.assign(new Error(qaReport.summary), { pipelineState: "NEEDS_ARCHITECTURE_DECISION" });
      state.attempts[qa.id] += 1;
      if (state.attempts[qa.id] >= qa.budget.repair_attempts) throw Object.assign(new Error(`QA repair limit reached: ${qaReport.summary}`), { pipelineState: "BLOCKED_REPAIR_LIMIT" });
      advanceTask(state, qa.id, "VALIDATING");
      advanceTask(state, qa.id, "REPAIRING");
      state.attempts[backend.id] += 1;
      const repairKey = repairCommitKey(backend.id, state.attempts[qa.id]);
      state.commits[repairKey] = await runBackend(qaReport);
      advanceTask(state, qa.id, "RUNNING");
      atomicJson(statePath, state);
      }
      advanceTask(state, qa.id, "VALIDATING");
      advanceTask(state, qa.id, "COMPLETED");
      advanceTask(state, qa.id, "INTEGRATED");
      atomicJson(statePath, state);
    }
    if (!qaReport || qaReport.result !== "PASS") throw new Error("Integrated QA report is missing or not PASS");

    const reviewer = document.tasks.find((task) => task.role.primary === "reviewer");
    let review;
    if (state.tasks[reviewer.id] !== "INTEGRATED") {
      advanceTask(state, reviewer.id, "READY");
      advanceTask(state, reviewer.id, "RUNNING");
      const reviewWorktree = createWorktree(repoRoot, worktreeRoot, document, reviewer, "grok", 0);
      try {
      const diff = command("git", ["diff", "--stat", "origin/main...HEAD"], { cwd: repoRoot });
      consumeProviderCall(state, "grok", config.provider_call_limits.grok);
      atomicJson(statePath, state);
      const result = await adapters.grok.run(reviewer, buildReviewPrompt(reviewer, spec, plan, architect, JSON.stringify(qaReport), diff));
      writeProviderLog(logRoot, reviewer, 0, result);
      if (!result.ok) throw Object.assign(new Error(`Grok reviewer failed: ${result.stderr || result.stdout}`), { pipelineState: "BLOCKED_PROVIDER" });
      review = result.structured_output;
      const policy = validateGrokArtifactOperations(reviewer, result.artifact_operations);
      if (!policy.ok || result.artifact_operations.length !== 1) throw new Error("Grok review artifact violates task scope");
      for (const operation of result.artifact_operations) atomicJson(resolveArtifactPath(reviewWorktree.path, operation.path), JSON.parse(operation.content));
      const commit = commitWorktree(reviewer, reviewWorktree, `docs: record ${document.feature.id} independent review`);
      state.commits[reviewer.id] = integrateCommit(repoRoot, commit);
      } finally {
        removeWorktree(repoRoot, reviewWorktree);
      }
      if (review.result === "NEEDS_PRODUCT_DECISION") throw Object.assign(new Error(review.summary), { pipelineState: "NEEDS_PRODUCT_DECISION" });
      if (review.result === "NEEDS_ARCHITECTURE_DECISION" || review.result === "REQUEST_CHANGES") throw Object.assign(new Error(review.summary), { pipelineState: "NEEDS_ARCHITECTURE_DECISION" });
      advanceTask(state, reviewer.id, "VALIDATING");
      advanceTask(state, reviewer.id, "COMPLETED");
      advanceTask(state, reviewer.id, "INTEGRATED");
    }

    state.state = transition(state.state, "VALIDATING");
    atomicJson(statePath, state);
    try {
      (hooks.validateRepository ?? validateRepository)(repoRoot);
    } catch (error) {
      throw Object.assign(error, { pipelineState: "BLOCKED_CI" });
    }
    state.state = transition(state.state, "COMPLETED");
    state.state = transition(state.state, "INTEGRATED");
    state.state = transition(state.state, "NEEDS_HUMAN_APPROVAL");
    state.updated_at = new Date().toISOString();
    atomicJson(statePath, state);
    const pr = (hooks.finalizePullRequest ?? finalizePullRequest)(repoRoot, branch);
    console.log(JSON.stringify({ feature: document.feature.id, state: state.state, commits: state.commits, pr: pr.number, merged: false }, null, 2));
    return state;
  } catch (error) {
    const blocker = error.pipelineState ?? (error.message.includes("scope violation") ? "BLOCKED_SCOPE" : error.message.includes("Integration conflict") ? "BLOCKED_INTEGRATION_CONFLICT" : "BLOCKED_PROVIDER");
    blockPipeline(state, blocker, statePath, error);
    throw error;
  } finally {
    if (lock !== undefined) closeSync(lock);
    if (existsSync(lockPath)) unlinkSync(lockPath);
  }
}
